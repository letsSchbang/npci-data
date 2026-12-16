"""Turn NPCI API responses into flat, typed rows."""

import re

# Fields that describe NPCI's CMS record, not the statistic.
META_FIELDS = {
    "id", "srno", "sr_no", "created_at", "updated_at", "published_at", "createdAt",
    "updatedAt", "publishedAt", "created_by_id", "updated_by_id", "locale",
    "product_name", "tab_name", "type_name", "year", "month", "month_value",
}

MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

_NUM = re.compile(r"^-?[\d,]*\.?\d+(e-?\d+)?$", re.I)


def parse_period(text: str) -> str:
    """'November-2026', 'Nov-26', 'Oct' + '2026' -> '2026-11'."""
    m = re.match(r"([A-Za-z]+)[-\s']*(\d{2,4})$", text.strip())
    if not m:
        raise ValueError(f"Unrecognised month: {text!r}")
    mon = MONTHS[m.group(1)[:3].lower()]
    year = int(m.group(2))
    if year < 100:
        year += 2000
    return f"{year:04d}-{mon:02d}"


def parse_value(v):
    """Clean NPCI's display strings into plain machine-readable values.

    Numbers keep NPCI's exact digits as text, so nothing is lost to float rounding:
    '31,12,916.56' -> '3112916.56', '89.18%' -> '89.18', '' -> None.
    Other text has its whitespace collapsed.
    """
    if v is None:
        return None
    if isinstance(v, (int, float)):
        return str(v)
    s = str(v).strip()
    if s.rstrip("%").strip().lower() in ("", "-", "na", "n/a", "null", "nan"):
        return None
    t = s.rstrip("%").strip()
    if _NUM.match(t):
        return t.replace(",", "")
    return re.sub(r"\s+", " ", s)


def header_columns(table_headers: dict | None) -> list[tuple[str, str]]:
    """Ordered (key, label) pairs from NPCI's table_headers, flattening sub-headers."""
    cols = []
    for h in sorted((table_headers or {}).get("headers", []), key=lambda h: h.get("order") or 0):
        subs = h.get("sub_headers") or []
        if subs:
            for s in sorted(subs, key=lambda s: s.get("order") or 0):
                if s.get("header_key"):
                    cols.append((s["header_key"], f"{h['header_name'].strip()}: {s['header_name'].strip()}"))
        elif h.get("header_key"):
            cols.append((h["header_key"], h["header_name"].strip()))
    return [(k, label) for k, label in cols if k not in META_FIELDS]


def result_rows(results) -> list[dict]:
    """NPCI returns either a list of rows or a dict of lists (e.g. MCC's tableDetail)."""
    if results is None:
        return []
    if isinstance(results, list):
        return results
    if isinstance(results, dict):
        rows = []
        for v in results.values():
            if isinstance(v, list):
                rows.extend(r for r in v if isinstance(r, dict))
        return rows
    return []


def clean_rows(raw_rows: list[dict], period: str | None, columns: list[tuple[str, str]]):
    """Keep statistic fields, parse values, put header columns first."""
    keys = [k for k, _ in columns]
    out = []
    for r in raw_rows:
        p = period
        if p is None:
            src = r.get("month") or r.get("month_value")
            p = parse_period(src if re.search(r"\d", str(src)) else f"{src}-{r.get('year')}")
        row = {"period": p}
        for k in keys:
            row[k] = parse_value(r.get(k))
        for k, v in r.items():
            if k not in META_FIELDS and k not in row:
                row[k] = parse_value(v)
        out.append(row)
    return out
