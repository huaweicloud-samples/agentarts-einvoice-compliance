from __future__ import annotations

from typing import Any, TypedDict


class InvoiceWorkflowState(TypedDict, total=False):
    invoice_id: str
    thread_id: str
    filename: str
    content_type: str
    local_path: str
    obs_key: str
    report_obs_key: str
    ocr_result: dict[str, Any]
    extracted_fields: dict[str, Any]
    low_confidence_fields: list[str]
    needs_human_review: bool
    human_reviewed: bool
    reviewer_note: str
    validation_result: dict[str, Any]
    passed_compliance: bool
    tax_receipt: dict[str, Any]
    uin: str
    status: str
    existing_invoice_numbers: list[str]
    audit_events: list[dict[str, Any]]
    error_message: str
