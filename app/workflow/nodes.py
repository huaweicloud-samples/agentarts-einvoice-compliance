"""LangGraph workflow nodes for the e-Invoice compliance pipeline."""

from __future__ import annotations

import json
import logging
from typing import Any

from langgraph.types import interrupt

from app.config import settings
from app.services.obs_client import storage_service
from app.services.tax_client import submit_einvoice
from app.workflow.ocr import run_multimodal_ocr
from app.workflow.rules.compliance_check import evaluate_invoice
from app.workflow.state import InvoiceWorkflowState

logger = logging.getLogger(__name__)

CRITICAL_FIELDS = (
    "invoice_number",
    "issue_date",
    "supplier_tin",
    "gst_no",
    "subtotal",
    "tax_amount",
    "total_amount",
)


def _append_audit(
    state: InvoiceWorkflowState,
    step: str,
    status: str,
    summary: str,
    actor: str = "workflow",
    payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    events = list(state.get("audit_events") or [])
    events.append(
        {
            "step": step,
            "actor": actor,
            "status": status,
            "summary": summary,
            "payload": payload,
        }
    )
    return events


async def upload_and_archive_node(state: InvoiceWorkflowState) -> dict[str, Any]:
    local_path = state["local_path"]
    filename = state["filename"]
    content_type = state.get("content_type", "image/png")
    invoice_id = state["invoice_id"]

    file_bytes = storage_service.read_local(local_path)
    obs_key_rel = f"invoices/{invoice_id}/{filename}"
    saved_local, obs_key = storage_service.upload_bytes(
        obs_key_rel, file_bytes, content_type=content_type
    )
    summary = (
        f"Archived original invoice to {obs_key}"
        if obs_key
        else f"Archived original invoice locally at {saved_local}"
    )
    return {
        "local_path": saved_local,
        "obs_key": obs_key,
        "status": "processing",
        "audit_events": _append_audit(state, "upload_and_archive", "ok", summary),
    }


async def multimodal_ocr_node(state: InvoiceWorkflowState) -> dict[str, Any]:
    file_bytes = storage_service.read_local(state["local_path"])
    ocr_result = await run_multimodal_ocr(
        file_bytes=file_bytes,
        filename=state["filename"],
        content_type=state.get("content_type", "image/png"),
    )
    fields = ocr_result.get("fields") or {}
    confidences = ocr_result.get("confidences") or {}
    threshold = settings.OCR_CONFIDENCE_THRESHOLD

    low_conf: list[str] = []
    for key in CRITICAL_FIELDS:
        score = confidences.get(key)
        if isinstance(score, (int, float)) and score < threshold:
            low_conf.append(key)

    needs_review = len(low_conf) > 0
    summary = (
        f"Multimodal OCR ({ocr_result.get('model')}) extracted {len(fields)} fields; "
        + (
            f"low confidence (< {threshold}) on: {', '.join(low_conf)}."
            if needs_review
            else "all critical fields above confidence threshold."
        )
    )
    return {
        "ocr_result": ocr_result,
        "extracted_fields": fields,
        "low_confidence_fields": low_conf,
        "needs_human_review": needs_review,
        "status": "awaiting_review" if needs_review else "processing",
        "audit_events": _append_audit(
            state,
            "multimodal_ocr",
            "warning" if needs_review else "ok",
            summary,
            payload={"low_confidence_fields": low_conf, "model": ocr_result.get("model")},
        ),
    }


async def human_review_node(state: InvoiceWorkflowState) -> dict[str, Any]:
    """Pause execution via LangGraph interrupt() for human verification of low-confidence fields."""
    resume_payload = interrupt(
        {
            "reason": "low_confidence_ocr",
            "threshold": settings.OCR_CONFIDENCE_THRESHOLD,
            "low_confidence_fields": state.get("low_confidence_fields") or [],
            "fields": state.get("extracted_fields") or {},
            "confidences": (state.get("ocr_result") or {}).get("confidences") or {},
        }
    )

    confirmed_fields = dict(state.get("extracted_fields") or {})
    reviewer_note = ""
    if isinstance(resume_payload, dict):
        if isinstance(resume_payload.get("fields"), dict):
            confirmed_fields.update(resume_payload["fields"])
        reviewer_note = str(resume_payload.get("reviewer_note") or "")

    return {
        "extracted_fields": confirmed_fields,
        "needs_human_review": False,
        "human_reviewed": True,
        "reviewer_note": reviewer_note,
        "status": "processing",
        "audit_events": _append_audit(
            state,
            "human_review",
            "ok",
            f"Human reviewer confirmed fields. {reviewer_note}".strip(),
            actor="human",
            payload={"confirmed_fields": confirmed_fields},
        ),
    }


async def validate_compliance_node(state: InvoiceWorkflowState) -> dict[str, Any]:
    """Run deterministic e-Invoice compliance rules directly in the Agent Runtime."""
    report = evaluate_invoice(
        state.get("extracted_fields") or {},
        state.get("existing_invoice_numbers") or [],
    )
    report["execution_env"] = "agent-runtime"

    passed = bool(report.get("passed"))
    return {
        "validation_result": report,
        "passed_compliance": passed,
        "status": "processing" if passed else "blocked",
        "audit_events": _append_audit(
            state,
            "validate_compliance",
            "ok" if passed else "error",
            f"[agent-runtime] {report.get('summary')}",
            payload={
                "passed": passed,
                "failed_codes": report.get("failed_codes") or [],
                "discrepancy": report.get("discrepancy"),
            },
        ),
    }


async def submit_to_tax_node(state: InvoiceWorkflowState) -> dict[str, Any]:
    fields = state.get("extracted_fields") or {}
    # Mock Tax validates string fields strictly. Normalize optional string fields
    # that OCR may return as null so they are sent as "" rather than rejected by
    # the downstream Pydantic model.
    payload = {
        "invoice_id": state["invoice_id"],
        "invoice_number": fields.get("invoice_number") or "",
        "issue_date": fields.get("issue_date") or "",
        "supplier_name": fields.get("supplier_name") or "",
        "supplier_tin": fields.get("supplier_tin") or "",
        "gst_no": fields.get("gst_no") or "",
        "buyer_name": fields.get("buyer_name") or "",
        "currency": fields.get("currency") or "MYR",
        "subtotal": fields.get("subtotal"),
        "tax_amount": fields.get("tax_amount"),
        "total_amount": fields.get("total_amount"),
    }
    receipt = await submit_einvoice(payload)
    uin = str(receipt.get("uin") or "")
    return {
        "tax_receipt": receipt,
        "uin": uin,
        "status": "submitted",
        "audit_events": _append_audit(
            state,
            "submit_to_tax",
            "ok",
            f"Submitted via {receipt.get('channel')}; received UIN {uin}.",
            payload=receipt,
        ),
    }


async def persist_audit_node(state: InvoiceWorkflowState) -> dict[str, Any]:
    invoice_id = state["invoice_id"]
    report_obj = {
        "invoice_id": invoice_id,
        "filename": state.get("filename"),
        "status": state.get("status"),
        "uin": state.get("uin", ""),
        "extracted_fields": state.get("extracted_fields") or {},
        "validation_result": state.get("validation_result") or {},
        "tax_receipt": state.get("tax_receipt"),
        "audit_events": state.get("audit_events") or [],
    }
    report_bytes = json.dumps(report_obj, ensure_ascii=False, indent=2).encode("utf-8")
    _, report_obs_key = storage_service.upload_bytes(
        f"reports/{invoice_id}/compliance_report.json",
        report_bytes,
        content_type="application/json",
    )
    summary = (
        f"Saved compliance report to {report_obs_key}"
        if report_obs_key
        else "Saved compliance report to local storage."
    )
    return {
        "report_obs_key": report_obs_key,
        "audit_events": _append_audit(state, "persist_audit", "ok", summary),
    }
