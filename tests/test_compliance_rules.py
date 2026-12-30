from app.workflow.rules.compliance_check import evaluate_invoice


def test_compliant_invoice_passes():
    fields = {
        "invoice_number": "INV-2026-0001",
        "issue_date": "2026-12-20",
        "supplier_name": "KL Cloud Systems Sdn Bhd",
        "supplier_tin": "C2584910200",
        "gst_no": "W10-1808-32000123",
        "buyer_name": "Penang Retail Holdings Bhd",
        "subtotal": 1000.0,
        "tax_amount": 60.0,
        "total_amount": 1060.0,
    }
    report = evaluate_invoice(fields, existing_invoice_numbers=[])
    assert report["passed"] is True
    assert report["failed_codes"] == []
    assert report["discrepancy"] is None


def test_invalid_math_and_missing_gst_blocked():
    fields = {
        "invoice_number": "INV-2026-0002",
        "issue_date": "2026-12-21",
        "supplier_name": "Apex Digital Supplies Sdn Bhd",
        "supplier_tin": "C1122334455",
        "gst_no": "",
        "buyer_name": "Penang Retail Holdings Bhd",
        "subtotal": 1000.0,
        "tax_amount": 60.0,
        "total_amount": 1250.0,
    }
    report = evaluate_invoice(fields, existing_invoice_numbers=[])
    assert report["passed"] is False
    assert "R02" in report["failed_codes"]
    assert "R03" in report["failed_codes"]
    assert report["discrepancy"]["difference"] == 190.0


def test_duplicate_invoice_blocked():
    fields = {
        "invoice_number": "INV-2026-0001",
        "issue_date": "2026-12-20",
        "supplier_name": "KL Cloud Systems Sdn Bhd",
        "supplier_tin": "C2584910200",
        "gst_no": "W10-1808-32000123",
        "buyer_name": "Penang Retail Holdings Bhd",
        "subtotal": 1000.0,
        "tax_amount": 60.0,
        "total_amount": 1060.0,
    }
    report = evaluate_invoice(fields, existing_invoice_numbers=["INV-2026-0001"])
    assert report["passed"] is False
    assert "R05" in report["failed_codes"]
