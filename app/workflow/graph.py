"""Compile the fixed LangGraph StateGraph for e-Invoice compliance."""

from __future__ import annotations

from langgraph.graph import END, START, StateGraph

from app.database import get_checkpointer
from app.workflow.nodes import (
    human_review_node,
    multimodal_ocr_node,
    persist_audit_node,
    submit_to_tax_node,
    upload_and_archive_node,
    validate_compliance_node,
)
from app.workflow.state import InvoiceWorkflowState


def _route_after_ocr(state: InvoiceWorkflowState) -> str:
    if state.get("needs_human_review"):
        return "human_review"
    return "validate_compliance"


def _route_after_validation(state: InvoiceWorkflowState) -> str:
    if state.get("passed_compliance"):
        return "submit_to_tax"
    return "persist_audit"


def build_invoice_workflow():
    builder = StateGraph(InvoiceWorkflowState)

    builder.add_node("upload_and_archive", upload_and_archive_node)
    builder.add_node("multimodal_ocr", multimodal_ocr_node)
    builder.add_node("human_review", human_review_node)
    builder.add_node("validate_compliance", validate_compliance_node)
    builder.add_node("submit_to_tax", submit_to_tax_node)
    builder.add_node("persist_audit", persist_audit_node)

    builder.add_edge(START, "upload_and_archive")
    builder.add_edge("upload_and_archive", "multimodal_ocr")
    builder.add_conditional_edges(
        "multimodal_ocr",
        _route_after_ocr,
        {
            "human_review": "human_review",
            "validate_compliance": "validate_compliance",
        },
    )
    builder.add_edge("human_review", "validate_compliance")
    builder.add_conditional_edges(
        "validate_compliance",
        _route_after_validation,
        {
            "submit_to_tax": "submit_to_tax",
            "persist_audit": "persist_audit",
        },
    )
    builder.add_edge("submit_to_tax", "persist_audit")
    builder.add_edge("persist_audit", END)

    return builder.compile(checkpointer=get_checkpointer())


invoice_workflow = build_invoice_workflow()
