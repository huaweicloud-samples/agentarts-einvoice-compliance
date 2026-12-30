"""Country-specific e-Invoice field & tax ID profiles (MY, SG, VN)."""

from __future__ import annotations

from typing import Any

COUNTRY_PROFILES: dict[str, dict[str, Any]] = {
    "MY": {
        "name": "Malaysia (MyInvois)",
        "currency": "MYR",
        "required_fields": [
            "invoice_number",
            "issue_date",
            "supplier_name",
            "supplier_tin",
            "buyer_name",
            "buyer_tin",
            "subtotal",
            "tax_amount",
            "total_amount",
        ],
        "tax_id_fields": [
            ("supplier_tin", "Supplier TIN"),
            ("gst_no", "SST Reg No."),
            ("msic_code", "MSIC Code"),
        ],
        "max_tax_rate": 25.0,
    },
    "SG": {
        "name": "Singapore (InvoiceNow / PINT-SG)",
        "currency": "SGD",
        "required_fields": [
            "invoice_number",
            "issue_date",
            "supplier_name",
            "supplier_tin",
            "buyer_name",
            "subtotal",
            "tax_amount",
            "total_amount",
        ],
        "tax_id_fields": [
            ("supplier_tin", "Supplier UEN"),
            ("gst_no", "GST Registration No. (GSTN)"),
            ("peppol_id", "Peppol ID (0195:SGUEN...)"),
        ],
        "max_tax_rate": 25.0,
    },
    "VN": {
        "name": "Vietnam (Hóa đơn điện tử)",
        "currency": "VND",
        "required_fields": [
            "invoice_number",
            "issue_date",
            "supplier_name",
            "supplier_tin",
            "buyer_name",
            "subtotal",
            "tax_amount",
            "total_amount",
        ],
        "tax_id_fields": [
            ("supplier_tin", "Supplier MST (Mã số thuế)"),
        ],
        "extra_fields": ["invoice_template", "invoice_symbol", "tax_authority_code"],
        "max_tax_rate": 25.0,
    },
}


def get_country_profile(country: str | None) -> tuple[str, dict[str, Any]]:
    code = str(country or "MY").strip().upper()
    if code not in COUNTRY_PROFILES:
        code = "MY"
    return code, COUNTRY_PROFILES[code]
