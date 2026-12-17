"""Turn the repo's CSVs into SQL batches for the connector's D1 database.

Writes one file per dataset into the output folder. Each file holds SQL
statements separated by a line '--;;'. The Worker's /admin/<key>/load
endpoint runs one file as a single D1 batch, so a table is swapped in
whole or not at all.

    python mcp/build_sql.py [out_dir]          # default: mcp/sql
"""
import csv, json, re, sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "mcp" / "sql"
MAX_STMT = 90_000  # D1 caps one statement at 100 KB
SEP = "\n--;;\n"

APP_ALIASES = {
    "google pay": "Google Pay", "googlepay": "Google Pay",
    "paytm payments bank app": "Paytm", "paytm (ocl)": "Paytm", "paytm": "Paytm",
    "cred": "CRED", "cheq": "CheQ", "bharat pe": "BharatPe", "bharatpe": "BharatPe",
    "fam app by trio": "FamApp", "fam pay by trio": "FamApp", "famapp by trio": "FamApp",
    "fampay by trio": "FamApp", "famapp": "FamApp", "fampay": "FamApp",
    "amazon pay": "Amazon Pay", "phonepe": "PhonePe", "navi": "Navi",
    "bhim": "BHIM", "super.money": "super.money", "supermoney": "super.money",
}


def clean_app(name):
    s = re.sub(r"[\*#\^@]+", "", name or "").strip()
    s = re.sub(r"\s+", " ", s)
    return APP_ALIASES.get(s.lower(), s)


def clean_state(name):
    s = (name or "").replace("#", "").strip()
    s = re.sub(r"\s+Total$", "", s, flags=re.I).upper().strip()
    s = s.replace(" & ", " AND ")
    if s.startswith("ANDAMAN"):
        s = "ANDAMAN AND NICOBAR ISLANDS"
    if s.startswith("UNCLASSIFIED"):
        s = "UNCLASSIFIED"
    return s


# extra columns derived from raw ones: table -> (column, function(row))
DERIVED = {
    "upi_apps": [("app", lambda r: clean_app(r["application_name"]))],
    "upi_statewise": [("state", lambda r: clean_state(r["state_union_territory"]))],
}


def lit(v, kind):
    if v is None or v == "":
        return "NULL"
    if kind == "REAL":
        try:
            float(v)
            return v
        except ValueError:
            return "NULL"
    return "'" + str(v).replace("'", "''") + "'"


def build(res):
    path = ROOT / res["path"]
    table = path.stem
    fields = res["schema"]["fields"]
    cols = [(f["name"], "REAL" if f["type"] in ("number", "integer") else "TEXT") for f in fields]
    extra = DERIVED.get(table, [])
    allcols = cols + [(c, "TEXT") for c, _ in extra]
    rows = list(csv.DictReader(path.open(newline="", encoding="utf-8")))
    if table == "upi_apps":
        # one spelling per app: the one used in the latest month
        key = lambda n: re.sub(r"(upi)$", "", re.sub(r"[^a-z0-9]", "", n.lower())) or n
        canon = {}
        for r in sorted(rows, key=lambda r: r["period"]):
            canon[key(clean_app(r["application_name"]))] = clean_app(r["application_name"])
        extra = [("app", lambda r: canon[key(clean_app(r["application_name"]))])]
    periods = sorted(r["period"] for r in rows if r.get("period"))

    new = f"{table}__new"
    stmts = [
        f"DROP TABLE IF EXISTS {new}",
        f"CREATE TABLE {new} (" + ", ".join(f'"{c}" {t}' for c, t in allcols) + ")",
    ]
    head = f"INSERT INTO {new} (" + ", ".join(f'"{c}"' for c, _ in allcols) + ") VALUES "
    buf, size = [], len(head)
    for r in rows:
        vals = [lit(r.get(c), t) for c, t in cols] + [lit(fn(r), "TEXT") for _, fn in extra]
        tup = "(" + ",".join(vals) + ")"
        if buf and size + len(tup) + 1 > MAX_STMT:
            stmts.append(head + ",".join(buf))
            buf, size = [], len(head)
        buf.append(tup)
        size += len(tup) + 1
    if buf:
        stmts.append(head + ",".join(buf))
    stmts += [
        f"DROP TABLE IF EXISTS {table}",
        f"ALTER TABLE {new} RENAME TO {table}",
        f"CREATE INDEX IF NOT EXISTS idx_{table}_period ON {table}(period)",
        "CREATE TABLE IF NOT EXISTS _meta (name TEXT PRIMARY KEY, title TEXT, description TEXT, "
        "rows INTEGER, min_period TEXT, max_period TEXT, columns TEXT, loaded_at TEXT)",
        "INSERT OR REPLACE INTO _meta VALUES (" + ",".join([
            lit(table, "TEXT"), lit(res.get("title", table), "TEXT"),
            lit(res.get("description", ""), "TEXT"), str(len(rows)),
            lit(periods[0] if periods else "", "TEXT"), lit(periods[-1] if periods else "", "TEXT"),
            lit(json.dumps([c for c, _ in allcols]), "TEXT"),
            lit(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "TEXT"),
        ]) + ")",
    ]
    return table, SEP.join(stmts)


def main():
    pkg = json.loads((ROOT / "datapackage.json").read_text())
    OUT.mkdir(parents=True, exist_ok=True)
    for res in pkg["resources"]:
        table, sql = build(res)
        (OUT / f"{table}.sql").write_text(sql, encoding="utf-8")
        print(f"{table}.sql {len(sql):,} bytes")


if __name__ == "__main__":
    main()
