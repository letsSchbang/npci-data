# NPCI UPI data

UPI statistics from [npci.org.in](https://www.npci.org.in/), as plain CSV files you can load with one line of code.

NPCI publishes detailed UPI figures every month: totals, app-wise and bank-wise numbers, merchant categories, and state and district breakdowns. They are only available as tables on its website. This repository collects them twice a week and stores them here as CSV, with a consistent layout and full history.

This project is independent. It is not affiliated with, endorsed by or sponsored by NPCI.

## Datasets

All files are in [`data/upi/`](data/upi). Each row has a `period` column (`YYYY-MM`, the month the figures refer to). Volumes are in millions of transactions and values in crore rupees, as NPCI reports them, unless the column name says otherwise. Percent columns hold the number without the `%` sign.

<!-- datasets:start -->
| File | What it has | Months | Rows |
|---|---|---|---|
| [`upi_monthly.csv`](data/upi/upi_monthly.csv) | Banks live on UPI, transaction volume (million) and value (crore) per month, from April 2016. | 2016-04 to 2026-11 | 128 |
| [`upi_p2p_p2m.csv`](data/upi/upi_p2p_p2m.csv) | Monthly person-to-person and person-to-merchant volume and value. | 2022-01 to 2026-11 | 59 |
| [`upi_apps.csv`](data/upi/upi_apps.csv) | Volume and value per UPI app, split into customer-initiated, B2C, B2B and on-us transactions. | 2022-01 to 2026-11 | 4,538 |
| [`upi_statewise.csv`](data/upi/upi_statewise.csv) | Volume and value by state (from April 2023) and by district (from March 2026). | 2023-04 to 2026-10 | 7,831 |
| [`upi_mcc.csv`](data/upi/upi_mcc.csv) | P2M volume and value by merchant category code (ISO 18245). | 2022-01 to 2026-11 | 1,829 |
| [`upi_mcc_other.csv`](data/upi/upi_mcc_other.csv) | Additional merchant categories NPCI reports outside the top-MCC table. | 2024-04 to 2026-11 | 254 |
| [`upi_banks_remitter.csv`](data/upi/upi_banks_remitter.csv) | Remitter (payer) bank volume, approval, decline and debit-reversal rates. | 2022-01 to 2026-11 | 2,950 |
| [`upi_banks_beneficiary.csv`](data/upi/upi_banks_beneficiary.csv) | Beneficiary (payee) bank volume, approval and decline rates. | 2022-01 to 2026-11 | 2,950 |
| [`upi_banks_volume_value.csv`](data/upi/upi_banks_volume_value.csv) | Volume and value for the top 50 UPI member banks. | 2022-01 to 2026-11 | 3,030 |
| [`upi_psp_payer.csv`](data/upi/upi_psp_payer.csv) | Volume, approval, business-decline and technical-decline rates for the top payer PSP banks. | 2022-01 to 2026-11 | 885 |
| [`upi_psp_payee.csv`](data/upi/upi_psp_payee.csv) | Volume, approval, business-decline and technical-decline rates for the top payee PSP banks. | 2022-01 to 2026-11 | 885 |
| [`upi_chargeback.csv`](data/upi/upi_chargeback.csv) | Transactions, chargebacks received, re-presented and accepted, per beneficiary bank. | 2022-01 to 2026-10 | 23,445 |
| [`upi_credit_line_apps.csv`](data/upi/upi_credit_line_apps.csv) | Credit-line-on-UPI transactions per app. NPCI only serves recent months; this repo keeps each month once fetched. | 2026-09 to 2026-11 | 18 |
| [`upi_credit_line_issuers.csv`](data/upi/upi_credit_line_issuers.csv) | Credit-line-on-UPI transactions per issuing bank. NPCI only serves recent months; this repo keeps each month once fetched. | 2026-09 to 2026-11 | 18 |
| [`upi_circle_apps.csv`](data/upi/upi_circle_apps.csv) | UPI Circle (delegated payments) transactions per app. NPCI only serves recent months; this repo keeps each month once fetched. | 2026-09 to 2026-11 | 15 |
| [`upi_bioauth_apps.csv`](data/upi/upi_bioauth_apps.csv) | Biometric-authenticated UPI transactions per app. NPCI only serves recent months; this repo keeps each month once fetched. | 2026-09 to 2026-11 | 50 |
| [`upi_lite_apps.csv`](data/upi/upi_lite_apps.csv) | UPI Lite (small-value, up to Rs 200 per NPCI) transactions per app. NPCI only serves recent months; this repo keeps each month once fetched. | 2026-09 to 2026-11 | 33 |
<!-- datasets:end -->

Column descriptions, with NPCI's original header text, are in [`datapackage.json`](datapackage.json) (a [Frictionless Data Package](https://datapackage.org/)) and [`data/manifest.json`](data/manifest.json).

## Use it

Python:

```python
import pandas as pd

base = "https://raw.githubusercontent.com/letsSchbang/npci-data/main/data/upi/"
monthly = pd.read_csv(base + "upi_monthly.csv")
apps = pd.read_csv(base + "upi_apps.csv")
```

DuckDB:

```sql
SELECT period, state_union_territory, district, volume_in_mn
FROM 'https://raw.githubusercontent.com/letsSchbang/npci-data/main/data/upi/upi_statewise.csv'
WHERE level = 'district' AND period = '2026-10'
ORDER BY volume_in_mn DESC
LIMIT 10;
```

Or open any CSV in Excel or Google Sheets.

## Things to know about the data

- **NPCI revises figures.** Every run refetches the last three months, so a revision shows up as a change in that month's rows. The git history of each file is the record of what NPCI showed and when.
- **State and district rows share one file.** `upi_statewise.csv` has state-level rows from April 2023 to February 2026 and district-level rows from March 2026. The `level` column says which. Do not add the two together.
- **Names change over time.** Banks and apps appear under slightly different names across months (for example "State Bank Of India" and "State Bank of India"). Some app names carry NPCI's footnote markers such as `#`. They are kept as NPCI published them.
- **Some rows are subtotals.** `upi_mcc.csv` includes NPCI's "Others" and "Total" rows for the "All Other Categories" group, with an empty `mcc`. Filter them out before summing.
- **NPCI sometimes lists the same name twice in a month.** A few apps appear twice in `upi_apps.csv` for the same month with different figures (for example two "Bajaj Finserv" rows in February 2023). Both rows are kept as published.
- **Not every table goes back the same distance.** NPCI's ecosystem tables start in January 2022. For credit lines, UPI Circle, biometric authentication and UPI Lite, NPCI's site only serves the last few months (September 2026 onward when this repository started). This repository keeps every month it has fetched, so these files will grow over time even after NPCI stops showing older months. Gaps are months where NPCI's site returns no data.
- **Partial months are excluded.** `upi_monthly.csv` only includes completed months.

## How it works

npci.org.in loads its statistics tables from JSON endpoints on the same site. The site's CDN rejects plain HTTP clients, so [`npci_data/update.py`](npci_data/update.py) opens the public statistics page in headless Chromium (via Playwright) and calls the endpoints the page itself uses, one request at a time with a pause between requests. It does not hide that it is automated or work around blocks.

A GitHub Actions [workflow](.github/workflows/update.yml) runs this on Mondays and Thursdays, runs [`scripts/validate.py`](scripts/validate.py), and commits any changes.

Run it yourself:

```bash
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
python -m npci_data.update          # recent months and any gaps
python -m npci_data.update --full   # everything (about 1,000 requests; takes a while)
python scripts/validate.py
python scripts/build_docs.py
```

## Licence and attribution

- **Code** is under the [MIT licence](LICENSE).
- **The cleaned data** is under [CC BY 4.0](LICENSE-DATA). This covers only this project's work: the collection, cleaning and file structure. The underlying statistics are published by NPCI, and this project claims no rights in them.
- No NPCI files, logos or other branded material are stored here.

If you use the data, please credit both: *Source: NPCI (npci.org.in), via letsSchbang/npci-data.*

NPCI notes that figures on its site may not add up because of rounding. This repository passes figures through as published and makes no guarantee of accuracy. Check important numbers against [npci.org.in](https://www.npci.org.in/).

If you represent NPCI and want something changed or removed, please [open an issue](https://github.com/letsSchbang/npci-data/issues). We would be glad to hand this repository over to NPCI to run as an official dataset.

## Why this exists

On the November 2026 episode of Nikhil Kamath's *WTF is Payments?* with NPCI, Razorpay and PhonePe, the panel discussed that NPCI publishes this data monthly but not in a form that is easy to process, and suggested putting it on GitHub as a dataset ([YouTube, around 2:41:22](https://www.youtube.com/watch?v=hBvInWQWpZ0&t=9682s)). This repository is that dataset.
