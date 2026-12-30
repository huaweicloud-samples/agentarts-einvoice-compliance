from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class AuditEventOut(BaseModel):
    id: int
    step: str
    actor: str
    status: str
    summary: str
    payload: dict[str, Any] | None = None
    created_at: datetime


class InvoiceSummaryOut(BaseModel):
    id: str
    thread_id: str
    filename: str
    status: str
    invoice_number: str | None = None
    supplier_name: str | None = None
    total_amount: float | None = None
    currency: str = "MYR"
    uin: str | None = None
    created_at: datetime
    updated_at: datetime


class InvoiceDetailOut(InvoiceSummaryOut):
    content_type: str
    obs_key: str
    report_obs_key: str
    ocr_result: dict[str, Any] | None = None
    validation_result: dict[str, Any] | None = None
    tax_receipt: dict[str, Any] | None = None
    error_message: str | None = None
    audit_events: list[AuditEventOut] = Field(default_factory=list)


class HumanReviewRequest(BaseModel):
    fields: dict[str, Any]
    reviewer_note: str = ""


class SampleInvoiceOut(BaseModel):
    id: str
    title: str
    scenario: str
    expected_outcome: str
    filename: str
