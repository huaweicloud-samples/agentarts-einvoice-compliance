"""REST + SSE endpoints for the e-Invoice compliance pipeline."""

from __future__ import annotations

import json
import mimetypes
import uuid
from pathlib import Path
from typing import Any, AsyncIterator

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from langgraph.types import Command

from app.config import settings
from app.models.invoice import AuditEvent, InvoiceRecord
from app.schemas.invoice import (
    AuditEventOut,
    HumanReviewRequest,
    InvoiceDetailOut,
    InvoiceSummaryOut,
    SampleInvoiceOut,
)
from app.services.obs_client import storage_service
from app.workflow.graph import invoice_workflow

router = APIRouter(tags=["Invoices"])

SAMPLES_META: list[SampleInvoiceOut] = [
    SampleInvoiceOut(
        id="example",
        title="Example Invoice",
        scenario="Sample invoice from database: CÔNG TY TNHH VẬN TẢI CIV · No. 0012280 · VND 300,000",
        expected_outcome="OCR → Human Review (if low confidence) → Compliance Validation",
        filename="sample_invoice.jpg",
    ),
    SampleInvoiceOut(
        id="compliant",
        title="Compliant Tax Invoice",
        scenario="Valid TIN/GST, subtotal $1,000 + tax $60 = total $1,060",
        expected_outcome="PASS → Submitted to Mock Tax → UIN Receipt",
        filename="sample_compliant.png",
    ),
    SampleInvoiceOut(
        id="invalid_math_tax",
        title="Non-Compliant Invoice (R02 & R03)",
        scenario="Missing GST No., subtotal $1,000 + tax $60 ≠ total $1,250 ($190 diff)",
        expected_outcome="BLOCKED → Discrepancy & Fix Suggestions (Not Sent)",
        filename="sample_invalid_math_tax.png",
    ),
    SampleInvoiceOut(
        id="blurry_low_conf",
        title="Blurry / Low-Confidence Invoice",
        scenario="Degraded image quality triggers OCR confidence < 0.85",
        expected_outcome="PAUSE → Human Confirmation → Resume Validation",
        filename="sample_blurry_low_conf.png",
    ),
]


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _to_detail(record: InvoiceRecord, events: list[AuditEvent]) -> InvoiceDetailOut:
    return InvoiceDetailOut(
        id=record.id,
        thread_id=record.thread_id,
        filename=record.filename,
        content_type=record.content_type,
        obs_key=record.obs_key,
        report_obs_key=record.report_obs_key,
        status=record.status,
        invoice_number=record.invoice_number,
        supplier_name=record.supplier_name,
        total_amount=record.total_amount,
        currency=record.currency,
        ocr_result=record.ocr_result,
        validation_result=record.validation_result,
        tax_receipt=record.tax_receipt,
        uin=record.uin,
        error_message=record.error_message,
        created_at=record.created_at,
        updated_at=record.updated_at,
        audit_events=[
            AuditEventOut(
                id=e.id,
                step=e.step,
                actor=e.actor,
                status=e.status,
                summary=e.summary,
                payload=e.payload,
                created_at=e.created_at,
            )
            for e in events
        ],
    )


async def _sync_audit_events(record: InvoiceRecord, events: list[dict[str, Any]]) -> None:
    existing_count = await AuditEvent.filter(invoice=record).count()
    for ev in events[existing_count:]:
        await AuditEvent.create(
            invoice=record,
            step=ev.get("step", "workflow"),
            actor=ev.get("actor", "workflow"),
            status=ev.get("status", "info"),
            summary=ev.get("summary", ""),
            payload=ev.get("payload"),
        )


async def _update_record_from_state(record: InvoiceRecord, state: dict[str, Any]) -> None:
    fields = state.get("extracted_fields") or {}
    if state.get("obs_key"):
        record.obs_key = state["obs_key"]
    if state.get("report_obs_key"):
        record.report_obs_key = state["report_obs_key"]
    if state.get("status"):
        record.status = state["status"]
        if state["status"] in ("submitted", "blocked", "processing", "completed"):
            record.error_message = None
    if fields.get("invoice_number"):
        record.invoice_number = str(fields["invoice_number"])
    if fields.get("supplier_name"):
        record.supplier_name = str(fields["supplier_name"])
    if fields.get("currency"):
        record.currency = str(fields["currency"])
    if fields.get("total_amount") is not None:
        try:
            record.total_amount = float(fields["total_amount"])
        except (ValueError, TypeError):
            pass
    if state.get("ocr_result") is not None:
        record.ocr_result = state["ocr_result"]
    if state.get("validation_result") is not None:
        record.validation_result = state["validation_result"]
    if state.get("tax_receipt") is not None:
        record.tax_receipt = state["tax_receipt"]
    if state.get("uin"):
        record.uin = state["uin"]
    await record.save()
    if state.get("audit_events"):
        await _sync_audit_events(record, state["audit_events"])


NODE_LABELS = {
    "__start__": "START",
    "upload_and_archive": "Archive",
    "multimodal_ocr": "Multimodal OCR",
    "human_review": "Human Review",
    "validate_compliance": "Rule Validation",
    "submit_to_tax": "Tax Submission",
    "persist_audit": "Persist Audit",
    "__end__": "END",
}

EDGE_CONDITIONS = {
    ("multimodal_ocr", "human_review"): "needs_human_review (confidence < 0.85) · interrupt()",
    ("multimodal_ocr", "validate_compliance"): "confidence ≥ 0.85",
    ("validate_compliance", "submit_to_tax"): "passed_compliance = true",
    ("validate_compliance", "persist_audit"): "passed_compliance = false (blocked, 跳过税局提交)",
}


@router.get("/workflow/graph")
async def get_workflow_graph() -> dict[str, Any]:
    """Expose the compiled LangGraph StateGraph topology for live visualization."""
    graph = invoice_workflow.get_graph()
    nodes = [
        {
            "id": node_id,
            "label": NODE_LABELS.get(node_id, node_id),
            "kind": "start"
            if node_id == "__start__"
            else "end"
            if node_id == "__end__"
            else "node",
        }
        for node_id in graph.nodes.keys()
    ]
    edges = [
        {
            "source": edge.source,
            "target": edge.target,
            "conditional": bool(edge.conditional),
            "condition": EDGE_CONDITIONS.get((edge.source, edge.target)),
        }
        for edge in graph.edges
    ]
    return {
        "engine": "LangGraph StateGraph",
        "entry": "__start__",
        "finish": "__end__",
        "checkpointer": "AsyncPostgresSaver",
        "interrupt_node": "human_review",
        "nodes": nodes,
        "edges": edges,
    }


@router.get("/samples", response_model=list[SampleInvoiceOut])
async def list_samples() -> list[SampleInvoiceOut]:
    return SAMPLES_META


@router.post("/invoices/upload", response_model=InvoiceDetailOut)
async def upload_invoice(
    file: UploadFile | None = File(default=None),
    sample_id: str | None = Form(default=None),
) -> InvoiceDetailOut:
    invoice_id = f"inv_{uuid.uuid4().hex[:12]}"
    thread_id = f"thr_{uuid.uuid4().hex[:12]}"

    if sample_id:
        sample = next((s for s in SAMPLES_META if s.id == sample_id), None)
        if not sample:
            raise HTTPException(status_code=404, detail=f"Unknown sample_id: {sample_id}")
        sample_path = Path(settings.SAMPLES_DIR) / sample.filename
        if not sample_path.exists():
            raise HTTPException(
                status_code=404,
                detail=f"Sample file not generated yet: {sample_path}. Run samples/generate_samples.py.",
            )
        filename = sample.filename
        content_type = mimetypes.guess_type(filename)[0] or "image/png"
        data = sample_path.read_bytes()
    elif file is not None:
        filename = file.filename or "invoice.png"
        content_type = file.content_type or mimetypes.guess_type(filename)[0] or "image/png"
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="Uploaded file is empty.")
        if len(data) > 20 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="File exceeds 20 MB limit.")
    else:
        raise HTTPException(status_code=400, detail="Provide either 'file' or 'sample_id'.")

    local_path = storage_service.save_local(f"uploads/{invoice_id}/{filename}", data)
    record = await InvoiceRecord.create(
        id=invoice_id,
        thread_id=thread_id,
        filename=filename,
        content_type=content_type,
        local_path=local_path,
        status="uploaded",
    )
    events = await AuditEvent.filter(invoice=record).all()
    return _to_detail(record, events)


@router.get("/invoices", response_model=list[InvoiceSummaryOut])
async def list_invoices(status: str | None = None, limit: int = 50) -> list[InvoiceSummaryOut]:
    qs = InvoiceRecord.all()
    if status:
        qs = qs.filter(status=status)
    records = await qs.limit(limit)
    return [
        InvoiceSummaryOut(
            id=r.id,
            thread_id=r.thread_id,
            filename=r.filename,
            status=r.status,
            invoice_number=r.invoice_number,
            supplier_name=r.supplier_name,
            total_amount=r.total_amount,
            currency=r.currency,
            uin=r.uin,
            created_at=r.created_at,
            updated_at=r.updated_at,
        )
        for r in records
    ]


@router.get("/invoices/{invoice_id}", response_model=InvoiceDetailOut)
async def get_invoice(invoice_id: str) -> InvoiceDetailOut:
    record = await InvoiceRecord.get_or_none(id=invoice_id)
    if not record:
        raise HTTPException(status_code=404, detail="Invoice not found.")
    events = await AuditEvent.filter(invoice=record).all()
    return _to_detail(record, events)


@router.get("/invoices/{invoice_id}/file")
async def get_invoice_file(invoice_id: str):
    record = await InvoiceRecord.get_or_none(id=invoice_id)
    if not record:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    # Local files live in the runtime sandbox and disappear when the session
    # ends. Historical invoices must be read back from the OBS archive.
    if record.local_path and Path(record.local_path).exists():
        return FileResponse(record.local_path, media_type=record.content_type, filename=record.filename)

    if record.obs_key:
        try:
            data = storage_service.read_obs(record.obs_key)
        except Exception as exc:
            raise HTTPException(status_code=404, detail=f"Invoice file unavailable: {exc}") from exc
        return Response(
            content=data,
            media_type=record.content_type or "application/octet-stream",
            headers={"Content-Disposition": f'inline; filename="{record.filename}"'},
        )

    raise HTTPException(status_code=404, detail="Invoice file not available locally or in OBS.")


@router.post("/invoices/{invoice_id}/run")
async def run_invoice_workflow(invoice_id: str):
    record = await InvoiceRecord.get_or_none(id=invoice_id)
    if not record:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    submitted_numbers = [
        r.invoice_number
        for r in await InvoiceRecord.filter(status="submitted").exclude(id=record.id).all()
        if r.invoice_number
    ]

    initial_state = {
        "invoice_id": record.id,
        "thread_id": record.thread_id,
        "filename": record.filename,
        "content_type": record.content_type,
        "local_path": record.local_path,
        "existing_invoice_numbers": submitted_numbers,
        "audit_events": [],
    }
    config = {"configurable": {"thread_id": record.thread_id}}

    async def event_stream() -> AsyncIterator[str]:
        accumulated: dict[str, Any] = dict(initial_state)
        try:
            async for chunk in invoice_workflow.astream(
                initial_state, config=config, stream_mode="updates"
            ):
                for node_name, node_output in chunk.items():
                    if node_name == "__interrupt__":
                        snapshot = await invoice_workflow.aget_state(config)
                        merged = {**accumulated, **dict(snapshot.values or {})}
                        await _update_record_from_state(record, merged)
                        record.status = "awaiting_review"
                        await record.save()
                        yield _sse(
                            "interrupt",
                            {
                                "invoice_id": record.id,
                                "status": "awaiting_review",
                                "interrupt": [
                                    item.value for item in (node_output or ())
                                ],
                            },
                        )
                        return
                    if isinstance(node_output, dict):
                        accumulated.update(node_output)
                    audit = None
                    if isinstance(node_output, dict) and node_output.get("audit_events"):
                        audit = node_output["audit_events"][-1]
                    yield _sse(
                        "step",
                        {
                            "invoice_id": record.id,
                            "node": node_name,
                            "status": node_output.get("status", "processing")
                            if isinstance(node_output, dict)
                            else "processing",
                            "audit": audit,
                        },
                    )

            snapshot = await invoice_workflow.aget_state(config)
            merged = {**accumulated, **dict(snapshot.values or {})}
            await _update_record_from_state(record, merged)
            events = await AuditEvent.filter(invoice=record).all()
            detail = _to_detail(record, events)
            yield _sse("done", detail.model_dump(mode="json"))
        except Exception as exc:
            record.status = "error"
            record.error_message = str(exc)
            await record.save()
            yield _sse("error", {"invoice_id": record.id, "message": str(exc)})

    return StreamingResponse(event_stream(), media_type="text/event-stream")


@router.post("/invoices/{invoice_id}/revalidate", response_model=InvoiceDetailOut)
async def revalidate_invoice(invoice_id: str, body: HumanReviewRequest) -> InvoiceDetailOut:
    """Allow editing fields on a blocked invoice and re-running compliance validation."""
    from app.services.tax_client import submit_einvoice
    from app.workflow.rules.compliance_check import evaluate_invoice

    record = await InvoiceRecord.get_or_none(id=invoice_id)
    if not record:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    submitted_numbers = [
        r.invoice_number
        for r in await InvoiceRecord.filter(status="submitted").exclude(id=record.id).all()
        if r.invoice_number
    ]

    updated_fields = dict((record.ocr_result or {}).get("fields") or {})
    updated_fields.update(body.fields or {})

    report = evaluate_invoice(updated_fields, existing_invoice_numbers=submitted_numbers)
    report["execution_env"] = "agent-runtime"

    ocr_result = dict(record.ocr_result or {})
    ocr_result["fields"] = updated_fields
    record.ocr_result = ocr_result
    record.validation_result = report
    if updated_fields.get("invoice_number"):
        record.invoice_number = str(updated_fields["invoice_number"])
    if updated_fields.get("supplier_name"):
        record.supplier_name = str(updated_fields["supplier_name"])
    if updated_fields.get("currency"):
        record.currency = str(updated_fields["currency"])
    if updated_fields.get("total_amount") is not None:
        try:
            record.total_amount = float(updated_fields["total_amount"])
        except (ValueError, TypeError):
            pass

    await AuditEvent.create(
        invoice=record,
        step="human_edit",
        actor="human",
        status="ok",
        summary=f"Edited blocked invoice fields and requested re-validation. {body.reviewer_note}".strip(),
        payload={"edited_fields": updated_fields},
    )

    if report.get("passed"):
        # Normalize nullable OCR/edit fields before submitting. The Mock Tax
        # Pydantic model requires string fields; VN B2C invoices may legitimately
        # have no GST number or buyer name.
        tax_payload = {
            "invoice_id": record.id,
            "invoice_number": updated_fields.get("invoice_number") or "",
            "issue_date": updated_fields.get("issue_date") or "",
            "supplier_name": updated_fields.get("supplier_name") or "",
            "supplier_tin": updated_fields.get("supplier_tin") or "",
            "gst_no": updated_fields.get("gst_no") or "",
            "buyer_name": updated_fields.get("buyer_name") or "",
            "currency": updated_fields.get("currency") or "MYR",
            "subtotal": float(updated_fields.get("subtotal") or 0),
            "tax_amount": float(updated_fields.get("tax_amount") or 0),
            "total_amount": float(updated_fields.get("total_amount") or 0),
        }
        receipt = await submit_einvoice(tax_payload)
        record.tax_receipt = receipt
        record.uin = str(receipt.get("uin") or "")
        record.status = "submitted"
        record.error_message = None
        await AuditEvent.create(
            invoice=record,
            step="submit_to_tax",
            actor="workflow",
            status="ok",
            summary=f"Submitted after re-validation via {receipt.get('channel')}; received UIN {record.uin}.",
            payload=receipt,
        )
    else:
        record.status = "blocked"
        await AuditEvent.create(
            invoice=record,
            step="validate_compliance",
            actor="workflow",
            status="error",
            summary=f"[agent-runtime] {report.get('summary')}",
            payload={
                "passed": False,
                "failed_codes": report.get("failed_codes") or [],
                "discrepancy": report.get("discrepancy"),
            },
        )

    await record.save()
    events = await AuditEvent.filter(invoice=record).all()
    return _to_detail(record, events)


@router.post("/invoices/{invoice_id}/review")
async def resume_invoice_review(invoice_id: str, body: HumanReviewRequest):
    record = await InvoiceRecord.get_or_none(id=invoice_id)
    if not record:
        raise HTTPException(status_code=404, detail="Invoice not found.")

    config = {"configurable": {"thread_id": record.thread_id}}

    async def event_stream() -> AsyncIterator[str]:
        try:
            cmd = Command(
                resume={
                    "fields": body.fields,
                    "reviewer_note": body.reviewer_note,
                }
            )
            async for chunk in invoice_workflow.astream(
                cmd, config=config, stream_mode="updates"
            ):
                for node_name, node_output in chunk.items():
                    if node_name == "__interrupt__":
                        continue
                    audit = None
                    if isinstance(node_output, dict) and node_output.get("audit_events"):
                        audit = node_output["audit_events"][-1]
                    yield _sse(
                        "step",
                        {
                            "invoice_id": record.id,
                            "node": node_name,
                            "status": node_output.get("status", "processing")
                            if isinstance(node_output, dict)
                            else "processing",
                            "audit": audit,
                        },
                    )

            snapshot = await invoice_workflow.aget_state(config)
            await _update_record_from_state(record, dict(snapshot.values))
            events = await AuditEvent.filter(invoice=record).all()
            detail = _to_detail(record, events)
            yield _sse("done", detail.model_dump(mode="json"))
        except Exception as exc:
            record.status = "error"
            record.error_message = str(exc)
            await record.save()
            yield _sse("error", {"invoice_id": record.id, "message": str(exc)})

    return StreamingResponse(event_stream(), media_type="text/event-stream")
