"""Sanity checks on data/upi/*.csv. Exits non-zero on errors; prints warnings.

    python scripts/validate.py
"""

import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = json.loads((ROOT / "data" / "manifest.json").read_text())
PERIOD = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")
NUMBER = re.compile(r"^-?\d*\.?\d+(e-?\d+)?$", re.I)

# Columns that identify a row within one month, per dataset.
KEYS = {
    "upi_monthly": [],
    "upi_p2p_p2m": [],
    "upi_apps": ["application_name"],
    "upi_psp_payer": ["payer_psp"],
    "upi_psp_payee": ["payee_psp"],
    "upi_mcc": ["type", "mcc", "description"],
    "upi_statewise": ["state_union_territory", "district"],
    "upi_banks_remitter": ["upi_remitter_banks"],
    "upi_banks_beneficiary": ["upi_beneficiary_banks"],
}

errors, warnings = [], []


def load(name):
    with (ROOT / MANIFEST[name]["file"]).open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def months_between(a, b):
    y, m = map(int, a.split("-"))
    out = []
    while f"{y:04d}-{m:02d}" <= b:
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


for name, meta in MANIFEST.items():
    path = ROOT / meta["file"]
    if not path.exists():
        errors.append(f"{name}: missing {meta['file']}")
        continue
    rows = load(name)
    if not rows:
        errors.append(f"{name}: no rows")
        continue
    if len(rows) != meta["rows"]:
        errors.append(f"{name}: manifest says {meta['rows']} rows, file has {len(rows)}")
    periods = [r["period"] for r in rows]
    bad = [p for p in periods if not PERIOD.match(p)]
    if bad:
        errors.append(f"{name}: bad period values {bad[:3]}")
    if periods != sorted(periods):
        errors.append(f"{name}: rows not sorted by period")

    # Columns that are numeric in most rows should be numeric in all non-empty rows.
    for col in rows[0].keys():
        vals = [r[col] for r in rows if r[col] != ""]
        nums = [v for v in vals if NUMBER.match(v)]
        if vals and len(nums) / len(vals) > 0.9 and len(nums) != len(vals):
            odd = sorted({v for v in vals if not NUMBER.match(v)})[:3]
            warnings.append(f"{name}.{col}: {len(vals) - len(nums)} non-numeric values, e.g. {odd}")
        if col != "period" and nums and any(float(v) < 0 for v in nums):
            warnings.append(f"{name}.{col}: negative values")

    keys = KEYS.get(name)
    if keys:
        dupes = [k for k, n in Counter((r["period"], *(r[c] for c in keys)) for r in rows).items() if n > 1]
        if dupes:
            warnings.append(f"{name}: {len(dupes)} duplicate rows on {['period', *keys]}, e.g. {dupes[:2]}")

    gaps = sorted(set(months_between(periods[0], periods[-1])) - set(periods))
    if gaps:
        warnings.append(f"{name}: months with no data from NPCI: {', '.join(gaps)}")

# Cross-check: P2P + P2M total should match the national monthly volume.
if "upi_p2p_p2m" in MANIFEST and "upi_monthly" in MANIFEST:
    monthly = {r["period"]: float(r["volume_in_mn"]) for r in load("upi_monthly") if r["volume_in_mn"]}
    for r in load("upi_p2p_p2m"):
        p, total = r["period"], float(r["total_volume_mn"] or 0)
        if p in monthly and monthly[p] and abs(total - monthly[p]) / monthly[p] > 0.01:
            warnings.append(f"cross-check {p}: P2P+P2M volume {total} vs monthly {monthly[p]}")

for w in warnings:
    print("WARN ", w)
for e in errors:
    print("ERROR", e)
print(f"{len(MANIFEST)} datasets checked: {len(errors)} errors, {len(warnings)} warnings")
sys.exit(1 if errors else 0)
