"""Standalone Mock Tax Authority Service (MyInvois / InvoiceNow simulator).

Runs on port 8005. Deployable on Huawei Cloud ECS via Terraform cloud-init
and exposed as an AgentArts MCP Gateway Target.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

app = FastAPI(
    title="Mock Tax Authority e-Invoice Service",
    version="1.0.0",
    description="Simulated tax authority endpoint returning UIN receipts for compliant e-Invoices.",
)

_RECEIPTS_BY_UIN: dict[str, dict[str, Any]] = {}
_UIN_BY_INVOICE_NO: dict[str, str] = {}


class TaxSubmissionRequest(BaseModel):
    invoice_id: str | None = None
    invoice_number: str
    issue_date: str
    supplier_name: str
    supplier_tin: str
    gst_no: str | None = None
    buyer_name: str | None = None
    currency: str = "MYR"
    subtotal: float
    tax_amount: float
    total_amount: float


@app.get("/health")
def health():
    return {
        "status": "ok",
        "service": "mock-tax",
        "submitted_count": len(_RECEIPTS_BY_UIN),
    }


@app.post("/v1/einvoice/submit")
def submit_einvoice(body: TaxSubmissionRequest):
    inv_no = body.invoice_number.strip().upper()
    if abs((body.subtotal + body.tax_amount) - body.total_amount) > 0.01:
        raise HTTPException(
            status_code=422,
            detail="Tax authority rejected invoice: subtotal + tax_amount != total_amount.",
        )

    if inv_no in _UIN_BY_INVOICE_NO:
        return _RECEIPTS_BY_UIN[_UIN_BY_INVOICE_NO[inv_no]]

    now = datetime.now(timezone.utc).isoformat()
    uin = f"MY-{datetime.now(timezone.utc).year}-{uuid.uuid4().hex[:10].upper()}"
    digest = hashlib.sha256(
        f"{uin}:{inv_no}:{body.supplier_tin}:{body.total_amount:.2f}:{now}".encode("utf-8")
    ).hexdigest()

    receipt = {
        "uin": uin,
        "status": "VALIDATED",
        "invoice_number": inv_no,
        "supplier_tin": body.supplier_tin,
        "total_amount": body.total_amount,
        "currency": body.currency,
        "submitted_at": now,
        "receipt_hash": digest,
    }
    _RECEIPTS_BY_UIN[uin] = receipt
    _UIN_BY_INVOICE_NO[inv_no] = uin
    return receipt


@app.get("/v1/einvoice/{uin}")
def get_receipt(uin: str):
    receipt = _RECEIPTS_BY_UIN.get(uin)
    if not receipt:
        raise HTTPException(status_code=404, detail="UIN receipt not found.")
    return receipt
