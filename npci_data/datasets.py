"""Which NPCI tables we mirror, and where each one comes from."""

from dataclasses import dataclass

BASE = "https://www.npci.org.in"
PRODUCT_PAGE = f"{BASE}/product/upi/product-statistics"
ECOSYSTEM_PAGE = f"{BASE}/product/ecosystem-statistics/upi"

# NPCI's ecosystem tables start in January 2022.
ECOSYSTEM_START = (2022, 1)
# NPCI's monthly product table starts in financial year 2016-17.
PRODUCT_FIRST_FY = 2016


@dataclass(frozen=True)
class Dataset:
    name: str          # output file name, without extension
    title: str         # human-readable title
    tab: str           # NPCI tab slug
    type: str = ""     # NPCI sub-type slug, if the tab has one
    entity: str = ""   # column that identifies the row within a month
    description: str = ""
    start: tuple[int, int] = ECOSYSTEM_START  # first month NPCI serves for this table


# One row per month: national totals.
UPI_MONTHLY = Dataset(
    name="upi_monthly",
    title="UPI monthly totals",
    tab="product-statistics-upi",
    entity="",
    description="Banks live on UPI, transaction volume (million) and value (crore) per month, from April 2016.",
)

ECOSYSTEM = [
    Dataset("upi_apps", "UPI apps (TPAP-wise)", "upi-apps", entity="application_name",
            description="Volume and value per UPI app, split into customer-initiated, B2C, B2B and on-us transactions."),
    Dataset("upi_p2p_p2m", "P2P and P2M split", "p2p-and-p2m-transactions",
            description="Monthly person-to-person and person-to-merchant volume and value."),
    Dataset("upi_psp_payer", "Top 15 payer PSPs", "top-15-psps", "payer", entity="payer_psp",
            description="Volume, approval, business-decline and technical-decline rates for the top payer PSP banks."),
    Dataset("upi_psp_payee", "Top 15 payee PSPs", "top-15-psps", "payee", entity="payee_psp",
            description="Volume, approval, business-decline and technical-decline rates for the top payee PSP banks."),
    Dataset("upi_mcc", "Merchant categories (top MCCs)", "mcc", "top-mccs", entity="mcc",
            description="P2M volume and value by merchant category code (ISO 18245)."),
    Dataset("upi_mcc_other", "Other prominent merchant categories", "mcc", "other-category", entity="description",
            description="Additional merchant categories NPCI reports outside the top-MCC table."),
    Dataset("upi_statewise", "State and district statistics", "statewise-statistic", entity="state_union_territory",
            start=(2023, 4),
            description="Volume and value by state (from April 2023) and by district (from March 2026)."),
    Dataset("upi_banks_remitter", "Top 50 remitter banks", "top50-member", "remitter", entity="upi_remitter_banks",
            description="Remitter (payer) bank volume, approval, decline and debit-reversal rates."),
    Dataset("upi_banks_beneficiary", "Top 50 beneficiary banks", "top50-member", "beneficiary", entity="upi_beneficiary_banks",
            description="Beneficiary (payee) bank volume, approval and decline rates."),
    Dataset("upi_banks_volume_value", "Top 50 members by volume and value", "top-50-mem-vol-val", entity="member_name",
            description="Volume and value for the top 50 UPI member banks."),
    Dataset("upi_chargeback", "Chargebacks by beneficiary bank", "chargeback", entity="beneficiary_bank",
            description="Transactions, chargebacks received, re-presented and accepted, per beneficiary bank."),
    Dataset("upi_credit_line_apps", "Credit lines on UPI, by app", "credit-line", "app-wise",
            start=(2025, 1),
            description="Credit-line-on-UPI transactions per app. NPCI only serves recent months; this repo keeps each month once fetched."),
    Dataset("upi_credit_line_issuers", "Credit lines on UPI, by issuer", "credit-line", "issuer-wise",
            start=(2025, 1),
            description="Credit-line-on-UPI transactions per issuing bank. NPCI only serves recent months; this repo keeps each month once fetched."),
    Dataset("upi_circle_apps", "UPI Circle, by app", "circle", "app-wise",
            start=(2025, 1),
            description="UPI Circle (delegated payments) transactions per app. NPCI only serves recent months; this repo keeps each month once fetched."),
    Dataset("upi_bioauth_apps", "Biometric authentication, by app", "bioauth", "app-wise",
            start=(2025, 1),
            description="Biometric-authenticated UPI transactions per app. NPCI only serves recent months; this repo keeps each month once fetched."),
    Dataset("upi_lite_apps", "UPI Lite, by app", "lite", "app-wise",
            start=(2025, 1),
            description="UPI Lite (small-value, up to Rs 200 per NPCI) transactions per app. NPCI only serves recent months; this repo keeps each month once fetched."),
]

ALL = [UPI_MONTHLY, *ECOSYSTEM]
