"""Regenerate datapackage.json and the dataset table in README.md from data/manifest.json.

    python scripts/build_docs.py
"""

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
manifest = json.loads((ROOT / "data" / "manifest.json").read_text())
order = ["upi_monthly", "upi_p2p_p2m", "upi_apps", "upi_statewise", "upi_mcc", "upi_mcc_other",
         "upi_banks_remitter", "upi_banks_beneficiary", "upi_banks_volume_value", "upi_psp_payer",
         "upi_psp_payee", "upi_chargeback", "upi_credit_line_apps", "upi_credit_line_issuers",
         "upi_circle_apps", "upi_bioauth_apps", "upi_lite_apps"]
names = [n for n in order if n in manifest] + [n for n in manifest if n not in order]

TEXT_COLS = {"application_name", "payer_psp", "payee_psp", "type", "description", "state_union_territory",
             "district", "level", "upi_remitter_banks", "upi_beneficiary_banks", "member_name", "code",
             "beneficiary_bank", "segment", "coverage", "mcc"}

resources = []
for n in names:
    m = manifest[n]
    fields = [{"name": "period", "type": "yearmonth", "description": "Month the figures refer to (YYYY-MM)"}]
    for c in m["columns"]:
        if c == "period":
            continue
        label = m["labels"].get(c, "")
        is_text = c in TEXT_COLS or not re.search(r"(volume|value|percent|ratio|count|txns|contribution|banks|_mn|_cr|chargeback|representment)", c)
        fields.append({"name": c, "type": "string" if is_text else "number",
                       **({"title": label} if label else {})})
    resources.append({
        "name": n.replace("_", "-"),
        "path": m["file"],
        "title": m["title"],
        "description": m["description"],
        "format": "csv",
        "mediatype": "text/csv",
        "encoding": "utf-8",
        "sources": [{"title": "NPCI", "path": m["source_page"]}],
        "schema": {"fields": fields},
    })

package = {
    "$schema": "https://datapackage.org/profiles/2.0/datapackage.json",
    "name": "npci-upi-statistics",
    "title": "NPCI UPI statistics, machine-readable",
    "description": "Monthly UPI statistics published by NPCI on npci.org.in, collected and cleaned into CSV. "
                   "Not affiliated with or endorsed by NPCI.",
    "homepage": "https://github.com/letsSchbang/npci-data",
    "licenses": [{"name": "CC-BY-4.0", "path": "https://creativecommons.org/licenses/by/4.0/",
                  "title": "Creative Commons Attribution 4.0 (covers this project's cleaning and structure only)"}],
    "sources": [{"title": "National Payments Corporation of India (NPCI)", "path": "https://www.npci.org.in/"}],
    "resources": resources,
}
(ROOT / "datapackage.json").write_text(json.dumps(package, indent=2, ensure_ascii=False) + "\n")

lines = ["| File | What it has | Months | Rows |", "|---|---|---|---|"]
for n in names:
    m = manifest[n]
    lines.append(f"| [`{Path(m['file']).name}`]({m['file']}) | {m['description']} | "
                 f"{m['first_period']} to {m['last_period']} | {m['rows']:,} |")
table = "\n".join(lines)

readme = ROOT / "README.md"
text = readme.read_text()
text = re.sub(r"<!-- datasets:start -->.*<!-- datasets:end -->",
              f"<!-- datasets:start -->\n{table}\n<!-- datasets:end -->", text, flags=re.S)
readme.write_text(text)
print(f"datapackage.json: {len(resources)} resources; README table updated")
