"""Self-contained e-Invoice compliance rule checker.

Designed to execute directly inside the Agent Runtime
(stdlib only, zero third-party dependencies).

Reads a JSON payload from argv[1] or stdin:
{
  "fields": { ... },
  "existing_invoice_numbers": ["INV-001", ...]
}
Prints structured JSON report to stdout.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any

REQUIRED_FIELDS = [
    "invoice_number",
    "issue_date",
    "supplier_name",
    "supplier_tin",
    "buyer_name",
    "subtotal",
    "tax_amount",
    "total_amount",
]

TIN_PATTERN = re.compile(r"^[A-Z0-9-]{8,20}$")
GST_PATTERN = re.compile(r"^[A-Z0-9-]{8,20}$")


def _to_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    try:
        return float(str(val).replace(",", "").replace("$", "").strip())
    except (ValueError, TypeError):
        return None


def evaluate_invoice(
    fields: dict[str, Any],
    existing_invoice_numbers: list[str] | None = None,
    country: str | None = None,
) -> dict[str, Any]:
    existing = {str(x).strip().upper() for x in (existing_invoice_numbers or []) if x}
    rules: list[dict[str, Any]] = []
    discrepancy: dict[str, Any] | None = None

    # Resolve country profile (fallback to MY when unspecified)
    country_code = str(country or fields.get("country") or "MY").strip().upper()
    if country_code not in ("MY", "SG", "VN"):
        country_code = "MY"

    # Human-readable labels matching the frontend form
    label_map = {
        "invoice_number": "Invoice Number",
        "issue_date": "Issue Date",
        "supplier_name": "Supplier Name",
        "supplier_tin": (
            "Supplier MST (Mã số thuế)"
            if country_code == "VN"
            else "Supplier UEN"
            if country_code == "SG"
            else "Supplier TIN"
        ),
        "gst_no": "GST Reg No. (GSTN)" if country_code == "SG" else "SST Reg No.",
        "buyer_name": "Buyer Name",
        "buyer_tin": (
            "Buyer MST"
            if country_code == "VN"
            else "Buyer UEN"
            if country_code == "SG"
            else "Buyer TIN"
        ),
        "currency": "Currency",
        "subtotal": "Subtotal",
        "tax_amount": "Tax Amount",
        "total_amount": "Total Amount",
    }

    # R01: Required fields completeness
    missing = [
        f
        for f in REQUIRED_FIELDS
        if fields.get(f) is None or str(fields.get(f)).strip() == ""
    ]
    missing_labels = [label_map.get(f, f) for f in missing]
    rules.append(
        {
            "code": "R01",
            "name": "Required Fields Completeness",
            "passed": len(missing) == 0,
            "severity": "error",
            "message": (
                f"[{country_code}] All mandatory e-Invoice fields are present."
                if not missing
                else f"[{country_code}] Missing mandatory fields: {', '.join(missing_labels)}"
            ),
            "suggestion": (
                ""
                if not missing
                else f"Please provide values for: {', '.join(missing_labels)} before submission."
            ),
        }
    )

    # R02: Country-aware Tax ID format
    supplier_tin = str(fields.get("supplier_tin") or "").strip().upper()
    gst_no = str(fields.get("gst_no") or "").strip().upper()
    r02_issues: list[str] = []
    if country_code == "VN":
        if not supplier_tin or not TIN_PATTERN.match(supplier_tin):
            r02_issues.append("supplier_tin (MST / Mã số thuế) is missing or invalid format (8-20 chars)")
    elif country_code == "SG":
        if not supplier_tin or not TIN_PATTERN.match(supplier_tin):
            r02_issues.append("supplier_tin (UEN) is missing or invalid format (8-20 alphanumeric)")
        if not gst_no or not GST_PATTERN.match(gst_no):
            r02_issues.append("gst_no (GST Reg No.) is missing or invalid format (8-20 alphanumeric)")
    else:
        if not supplier_tin or not TIN_PATTERN.match(supplier_tin):
            r02_issues.append("supplier_tin is missing or invalid format (8-20 alphanumeric)")
        if not gst_no or not GST_PATTERN.match(gst_no):
            r02_issues.append("gst_no is missing or invalid format (8-20 alphanumeric)")

    rules.append(
        {
            "code": "R02",
            "name": f"Tax ID Format ({country_code})",
            "passed": len(r02_issues) == 0,
            "severity": "error",
            "message": (
                f"[{country_code}] Tax ID format is valid ({supplier_tin})."
                if not r02_issues
                else "; ".join(r02_issues)
            ),
            "suggestion": (
                ""
                if not r02_issues
                else f"Verify the supplier's registered tax ID against the {country_code} tax authority registry."
            ),
        }
    )

    # R03: Amount reconciliation (subtotal + tax_amount == total_amount)
    subtotal = _to_float(fields.get("subtotal"))
    tax_amount = _to_float(fields.get("tax_amount"))
    total_amount = _to_float(fields.get("total_amount"))
    if subtotal is not None and tax_amount is not None and total_amount is not None:
        expected_total = round(subtotal + tax_amount, 2)
        diff = round(total_amount - expected_total, 2)
        r03_passed = abs(diff) <= 0.01
        if not r03_passed:
            discrepancy = {
                "subtotal": subtotal,
                "tax_amount": tax_amount,
                "expected_total": expected_total,
                "actual_total": total_amount,
                "difference": diff,
            }
        rules.append(
            {
                "code": "R03",
                "name": "Amount Reconciliation",
                "passed": r03_passed,
                "severity": "error",
                "message": (
                    f"subtotal ({subtotal:.2f}) + tax ({tax_amount:.2f}) = total ({total_amount:.2f})."
                    if r03_passed
                    else (
                        f"Math mismatch: {subtotal:.2f} + {tax_amount:.2f} = {expected_total:.2f}, "
                        f"but invoice total is {total_amount:.2f} (difference: {diff:+.2f})."
                    )
                ),
                "suggestion": (
                    ""
                    if r03_passed
                    else (
                        f"Update total_amount to {expected_total:.2f}, or verify tax_amount "
                        f"(expected {round(total_amount - subtotal, 2):.2f} for current total)."
                    )
                ),
            }
        )
    else:
        rules.append(
            {
                "code": "R03",
                "name": "Amount Reconciliation",
                "passed": False,
                "severity": "error",
                "message": "Cannot reconcile amounts because subtotal, tax_amount, or total_amount is missing or non-numeric.",
                "suggestion": "Ensure subtotal, tax_amount, and total_amount are valid numeric values.",
            }
        )

    # R04: Tax rate sanity check (0% - 25%)
    if subtotal and subtotal > 0 and tax_amount is not None:
        rate = round((tax_amount / subtotal) * 100, 2)
        r04_passed = 0.0 <= rate <= 25.0
        rules.append(
            {
                "code": "R04",
                "name": "Tax Rate Sanity Check",
                "passed": r04_passed,
                "severity": "warning" if r04_passed else "error",
                "message": (
                    f"Effective tax rate {rate:.2f}% is within acceptable APAC bounds (0%-25%)."
                    if r04_passed
                    else f"Effective tax rate {rate:.2f}% is outside valid bounds (0%-25%)."
                ),
                "suggestion": (
                    ""
                    if r04_passed
                    else "Check tax_amount against standard GST/SST/VAT rates (e.g. 6%, 8%, 9%)."
                ),
            }
        )
    else:
        rules.append(
            {
                "code": "R04",
                "name": "Tax Rate Sanity Check",
                "passed": True,
                "severity": "warning",
                "message": "Skipped tax rate check (subtotal <= 0).",
                "suggestion": "",
            }
        )

    # R05: Duplicate invoice detection
    inv_no = str(fields.get("invoice_number") or "").strip().upper()
    is_dup = bool(inv_no and inv_no in existing)
    rules.append(
        {
            "code": "R05",
            "name": "Duplicate Invoice Detection",
            "passed": not is_dup,
            "severity": "error",
            "message": (
                f"Invoice number {inv_no or '(empty)'} has not been previously submitted."
                if not is_dup
                else f"Duplicate invoice detected: {inv_no} has already been submitted."
            ),
            "suggestion": (
                ""
                if not is_dup
                else "Verify this is not a duplicate submission or issue a revised invoice number."
            ),
        }
    )

    failed_rules = [r for r in rules if not r["passed"] and r["severity"] == "error"]
    return {
        "passed": len(failed_rules) == 0,
        "rules": rules,
        "failed_codes": [r["code"] for r in failed_rules],
        "discrepancy": discrepancy,
        "summary": (
            "All compliance checks passed."
            if len(failed_rules) == 0
            else f"Intercepted: {len(failed_rules)} rule violation(s) ({', '.join(r['code'] for r in failed_rules)})."
        ),
    }


def main() -> None:
    if len(sys.argv) > 1:
        raw = sys.argv[1]
    else:
        raw = sys.stdin.read()
    data = json.loads(raw)
    report = evaluate_invoice(
        data.get("fields") or {},
        data.get("existing_invoice_numbers") or [],
    )
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    main()
