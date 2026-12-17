"""Update the CSV files in data/upi/ from npci.org.in.

    python -m npci_data.update            # refresh recent months, fill gaps
    python -m npci_data.update --full     # refetch everything
    python -m npci_data.update --only upi_apps upi_statewise
"""

import argparse
import asyncio
import csv
import datetime as dt
import io
import json
import sys
from pathlib import Path

from . import datasets as D
from .client import NPCIClient
from .normalize import clean_rows, header_columns, result_rows

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data" / "upi"
STATE = ROOT / "data" / "_state.json"
MANIFEST = ROOT / "data" / "manifest.json"
MONTH_ABBR = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTH_FULL = ["January", "February", "March", "April", "May", "June", "July", "August",
              "September", "October", "November", "December"]
PAGE_SIZE = 5000
FAILURES: list[str] = []  # periods that could not be fetched this run


def month_range(start: tuple[int, int], end: tuple[int, int]):
    y, m = start
    while (y, m) <= end:
        yield y, m
        m += 1
        if m == 13:
            y, m = y + 1, 1


def shift(ym: tuple[int, int], months: int) -> tuple[int, int]:
    i = ym[0] * 12 + (ym[1] - 1) + months
    return i // 12, i % 12 + 1


def period_str(ym) -> str:
    return f"{ym[0]:04d}-{ym[1]:02d}"


def read_csv(path: Path) -> tuple[list[str], list[dict]]:
    if not path.exists():
        return [], []
    with path.open(newline="", encoding="utf-8") as f:
        r = csv.DictReader(f)
        return list(r.fieldnames or []), list(r)


def to_cell(v) -> str:
    return "" if v is None else str(v)


def write_csv(path: Path, columns: list[str], rows: list[dict]) -> bool:
    """Write rows; return True if the file content changed."""
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({c: r.get(c, "") for c in columns})
    new = buf.getvalue()
    if path.exists() and path.read_text(encoding="utf-8") == new:
        return False
    path.write_text(new, encoding="utf-8")
    return True


def finalize(rows: list[dict], columns: list[str]):
    """Stringify cells and drop columns NPCI declares but never fills."""
    out = [{c: to_cell(r.get(c)) for c in columns} for r in rows]
    keep = [c for c in columns if c == "period" or any(r[c] != "" for r in out)]
    return [{c: r[c] for c in keep} for r in out], keep


def merge_columns(existing: list[str], fresh: list[str]) -> list[str]:
    cols = list(existing) if existing else ["period"]
    for c in fresh:
        if c not in cols:
            cols.append(c)
    return cols


async def fetch_ecosystem(client: NPCIClient, ds: D.Dataset, ym) -> tuple[list[tuple[str, str]], list[dict]] | None:
    params = {"product_name": "UPI", "tab_name": ds.tab, "type_name": ds.type, "year": ym[0],
              "month": MONTH_ABBR[ym[1] - 1], "page_no": 1, "sort_by": "asc", "size": PAGE_SIZE, "locale": "en"}
    body = await client.get("ecosystem-statistics/get-statistics", params)
    if body is None or not body.get("data"):
        return None
    data = body["data"]
    raw = result_rows(data.get("results"))
    total = data.get("totalCount") or len(raw)
    page = 1
    while len(raw) < total:
        page += 1
        more = await client.get("ecosystem-statistics/get-statistics", {**params, "page_no": page})
        extra = result_rows((more or {}).get("data", {}).get("results"))
        if not extra:
            break
        raw.extend(extra)
    if not raw:
        return None
    cols = header_columns(data.get("table_headers"))
    rows = clean_rows(raw, period_str(ym), cols)
    return cols, rows


def tidy_statewise(rows: list[dict]) -> None:
    """Set each row's level. NPCI sends the Unclassified total as a state row in most
    months, but in some as a district row with district '(BLANK)'; keep it a state row."""
    for r in rows:
        if str(r.get("state_union_territory") or "").lower().startswith("unclassified") \
                and str(r.get("district") or "").strip().upper() in ("", "(BLANK)", "BLANK"):
            r["district"] = None
        r["level"] = "district" if r.get("district") not in (None, "") else "state"


def tidy_mcc(rows: list[dict]) -> None:
    """NPCI changes the casing and spacing of MCC descriptions between months
    (e.g. Title Case with typos in Apr-Aug 2025). Use the latest wording for each code."""
    latest = {}
    for r in sorted(rows, key=lambda r: r["period"]):
        if r.get("mcc") and r.get("description"):
            latest[r["mcc"]] = r["description"]
    for r in rows:
        if r.get("mcc") in latest:
            r["description"] = latest[r["mcc"]]


POST = {"upi_statewise": tidy_statewise, "upi_mcc": tidy_mcc}


async def fetch_product_fy(client: NPCIClient, fy_start: int):
    params = {"product_name": "upi", "tab_name": D.UPI_MONTHLY.tab, "year_range": f"{fy_start}-{str(fy_start + 1)[2:]}",
              "excel_type": "monthly", "page_no": 1, "page_size": 100, "locale": "en"}
    body = await client.get("product-statistic/tab/detail", params)
    if body is None or not body.get("data"):
        return None
    data = body["data"]
    raw = result_rows(data.get("results"))
    if not raw:
        return None
    cols = header_columns(data.get("table_headers"))
    return cols, clean_rows(raw, None, cols)


def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


async def update_ecosystem(client, ds, state, today, full, refresh):
    path = DATA / f"{ds.name}.csv"
    columns, rows = read_csv(path)
    have = {r["period"] for r in rows}
    empty = state.setdefault(ds.name, {}).setdefault("empty", {})
    last_complete = shift((today.year, today.month), -1)
    recent_cutoff = period_str(shift(last_complete, -(refresh - 1)))
    stale_empty_cutoff = period_str(shift(last_complete, -6))

    todo = []
    for ym in month_range(ds.start, last_complete):
        p = period_str(ym)
        if full or p >= recent_cutoff:
            todo.append(ym)
        elif p not in have and not (p in empty and p < stale_empty_cutoff):
            todo.append(ym)

    results = await asyncio.gather(*(fetch_ecosystem(client, ds, ym) for ym in todo), return_exceptions=True)
    fetched = {}
    labels = load_json(MANIFEST, {}).get(ds.name, {}).get("labels", {})
    fresh_cols = []
    for ym, res in zip(todo, results):
        p = period_str(ym)
        if isinstance(res, Exception):
            FAILURES.append(f"{ds.name} {p}: {res}")
            continue
        if res is None:
            empty.setdefault(p, today.isoformat())
            continue
        empty.pop(p, None)
        cols, new_rows = res
        for k, label in cols:
            labels.setdefault(k, label)
        fresh_cols.extend(k for k, _ in cols)
        for r in new_rows:
            fresh_cols.extend(r.keys())
        fetched[p] = new_rows

    if not fetched and not rows:
        return None
    kept = [r for r in rows if r["period"] not in fetched]
    for p in sorted(fetched):
        kept.extend(fetched[p])
    kept.sort(key=lambda r: r["period"])
    if ds.name in POST:
        POST[ds.name](kept)
        if ds.name == "upi_statewise":
            fresh_cols.append("level")
    columns = merge_columns(columns, list(dict.fromkeys(fresh_cols)))
    rows_out, columns = finalize(kept, columns)
    changed = write_csv(path, columns, rows_out)
    return {"changed": changed, "rows": len(rows_out), "labels": labels, "columns": columns,
            "periods": sorted({r["period"] for r in rows_out}), "fetched": len(todo)}


async def update_monthly(client, state, today, full):
    ds = D.UPI_MONTHLY
    path = DATA / f"{ds.name}.csv"
    columns, rows = read_csv(path)
    current_fy = today.year if today.month >= 4 else today.year - 1
    fys = range(D.PRODUCT_FIRST_FY, current_fy + 1) if (full or not rows) else [current_fy - 1, current_fy]
    results = await asyncio.gather(*(fetch_product_fy(client, fy) for fy in fys), return_exceptions=True)
    labels = load_json(MANIFEST, {}).get(ds.name, {}).get("labels", {})
    fetched, fresh_cols = {}, []
    this_month = period_str((today.year, today.month))
    for fy, res in zip(fys, results):
        if isinstance(res, Exception):
            FAILURES.append(f"{ds.name} FY{fy}: {res}")
            continue
        if res is None:
            continue
        cols, new_rows = res
        for k, label in cols:
            labels.setdefault(k, label)
        fresh_cols.extend(k for k, _ in cols)
        for r in new_rows:
            if r["period"] >= this_month:
                continue  # skip the partial current month
            fresh_cols.extend(r.keys())
            fetched[r["period"]] = r
    kept = {r["period"]: r for r in rows}
    kept.update(fetched)
    columns = merge_columns(columns, list(dict.fromkeys(fresh_cols)))
    out = [kept[p] for p in sorted(kept)]
    rows_out, columns = finalize(out, columns)
    changed = write_csv(path, columns, rows_out)
    return {"changed": changed, "rows": len(rows_out), "labels": labels, "columns": columns,
            "periods": sorted(kept), "fetched": len(list(fys))}


async def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--full", action="store_true", help="refetch every period")
    ap.add_argument("--refresh", type=int, default=3, help="always refetch this many recent months (default 3)")
    ap.add_argument("--only", nargs="*", help="dataset names to update")
    args = ap.parse_args(argv)

    DATA.mkdir(parents=True, exist_ok=True)
    today = dt.date.today()
    state = load_json(STATE, {})
    manifest = load_json(MANIFEST, {})
    selected = [d for d in D.ALL if not args.only or d.name in args.only]

    async with NPCIClient(D.ECOSYSTEM_PAGE) as client:
        for ds in selected:
            if ds is D.UPI_MONTHLY:
                res = await update_monthly(client, state, today, args.full)
                page = D.PRODUCT_PAGE
            else:
                res = await update_ecosystem(client, ds, state, today, args.full, args.refresh)
                page = D.ECOSYSTEM_PAGE
            if res is None:
                print(f"{ds.name}: no data", file=sys.stderr)
                continue
            prev = manifest.get(ds.name, {})
            entry = {
                "title": ds.title,
                "description": ds.description,
                "file": f"data/upi/{ds.name}.csv",
                "source_page": page,
                "npci_tab": ds.tab,
                "npci_type": ds.type or None,
                "rows": res["rows"],
                "first_period": res["periods"][0] if res["periods"] else None,
                "last_period": res["periods"][-1] if res["periods"] else None,
                "columns": res["columns"],
                "labels": res["labels"],
                "updated": today.isoformat() if res["changed"] or "updated" not in prev else prev["updated"],
            }
            manifest[ds.name] = entry
            save(manifest, state)
            print(f"{ds.name}: {res['rows']} rows, {entry['first_period']}..{entry['last_period']}, "
                  f"{'changed' if res['changed'] else 'unchanged'} ({res['fetched']} periods checked)")
        print(f"API calls: {client.calls}")
        blocked = client.blocked

    save(manifest, state)

    # A failed period keeps its previous rows; the next run retries it.
    for f in FAILURES:
        print(f"::warning::{f}")
    if FAILURES:
        print(f"{len(FAILURES)} periods failed; the rest were saved.")
    if blocked:
        # Exit code 75 tells the workflow to try again from a new runner (new IP).
        print("::error::npci.org.in rejected every request from this runner (CDN block page).")
        sys.exit(75)
    # Many failures means NPCI is blocking or down: fail the job so someone notices.
    if len(FAILURES) >= 25:
        sys.exit(1)


def save(manifest, state):
    MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    STATE.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")


if __name__ == "__main__":
    asyncio.run(main())
