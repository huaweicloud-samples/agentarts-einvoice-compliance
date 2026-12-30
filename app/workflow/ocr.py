"""Multimodal LLM OCR using OpenAI-compatible Vision API (default: ModelArts MaaS deepseek-v4.1-flash)."""

from __future__ import annotations

import base64
import io
import json
import logging
import mimetypes
import re
from typing import Any

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

from app.config import settings

logger = logging.getLogger(__name__)

OCR_SYSTEM_PROMPT = """You are an expert APAC e-Invoice OCR & extraction engine (Malaysia MyInvois / Singapore InvoiceNow / Vietnam e-Invoice).
Examine the provided invoice image(s) carefully. A single image/document may contain ONE or MULTIPLE separate invoices.
Extract EVERY distinct invoice into the "invoices" array as strict JSON.
Do NOT guess blurred or unreadable characters; instead lower that field's confidence below 0.85.

Return ONLY valid JSON matching this schema:
{
  "invoices": [
    {
      "fields": {
        "country": "MY | SG | VN",
        "invoice_number": "string or null",
        "issue_date": "YYYY-MM-DD or null",
        "supplier_name": "string or null",
        "supplier_tin": "TIN (MY) / UEN (SG) / MST Mã số thuế (VN), string or null",
        "gst_no": "SST Reg No. (MY) / GSTN (SG), or null if VN",
        "msic_code": "MSIC Code (MY only) or null",
        "peppol_id": "Peppol ID e.g. 0195:SGUEN... (SG only) or null",
        "invoice_template": "Ký hiệu mẫu số hóa đơn (VN only) or null",
        "invoice_symbol": "Ký hiệu hóa đơn (VN only) or null",
        "tax_authority_code": "Mã của cơ quan thuế (VN only) or null",
        "buyer_name": "string or null",
        "buyer_tin": "string or null",
        "currency": "MYR | SGD | USD | VND | etc.",
        "subtotal": 0.0,
        "tax_amount": 0.0,
        "total_amount": 0.0,
        "line_items": [
          {"description": "string", "qty": 1, "unit_price": 0.0, "amount": 0.0}
        ]
      },
      "confidences": {
        "invoice_number": 0.0,
        "issue_date": 0.0,
        "supplier_name": 0.0,
        "supplier_tin": 0.0,
        "gst_no": 0.0,
        "buyer_name": 0.0,
        "buyer_tin": 0.0,
        "subtotal": 0.0,
        "tax_amount": 0.0,
        "total_amount": 0.0
      }
    }
  ],
  "notes": "short note on image quality, number of invoices found, or ambiguities"
}
"""


def _pdf_to_png_bytes(pdf_bytes: bytes, max_pages: int = 2) -> list[bytes]:
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf_bytes)
    images: list[bytes] = []
    for i in range(min(len(doc), max_pages)):
        page = doc[i]
        bitmap = page.render(scale=2.0)
        pil_image = bitmap.to_pil()
        buf = io.BytesIO()
        pil_image.save(buf, format="PNG")
        images.append(buf.getvalue())
    return images


def _extract_json(text: str) -> dict[str, Any]:
    text = text.strip()
    # Strip <think>...</think> blocks if present
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()
    fence = re.search(r"```(?:json)?\s*(\{.*\})\s*```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end != -1 and end > start:
            text = text[start : end + 1]
    if not text:
        raise ValueError("Multimodal OCR model returned empty content (no JSON found).")
    return json.loads(text)


async def run_multimodal_ocr(
    file_bytes: bytes, filename: str, content_type: str
) -> dict[str, Any]:
    """Call multimodal Vision LLM to extract structured invoice fields & confidences."""
    if not settings.VISION_MODEL_API_KEY:
        raise RuntimeError(
            "VISION_MODEL_API_KEY is not configured. Please set it in .env to run multimodal OCR."
        )

    is_pdf = content_type == "application/pdf" or filename.lower().endswith(".pdf")
    image_payloads: list[tuple[str, bytes]] = []
    if is_pdf:
        for png in _pdf_to_png_bytes(file_bytes):
            image_payloads.append(("image/png", png))
    else:
        mime = content_type
        if not mime or not mime.startswith("image/"):
            mime = mimetypes.guess_type(filename)[0] or "image/png"
        image_payloads.append((mime, file_bytes))

    content_blocks: list[dict[str, Any]] = [
        {
            "type": "text",
            "text": f"Extract structured e-Invoice fields and per-field confidence scores from '{filename}'.",
        }
    ]
    for mime, img_bytes in image_payloads:
        b64 = base64.b64encode(img_bytes).decode("utf-8")
        content_blocks.append(
            {
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            }
        )

    llm = ChatOpenAI(
        model=settings.VISION_MODEL_NAME,
        base_url=settings.VISION_MODEL_BASE_URL,
        api_key=settings.VISION_MODEL_API_KEY,
        temperature=0.0,
        max_tokens=settings.VISION_MODEL_MAX_TOKENS,
    )
    response = await llm.ainvoke(
        [
            SystemMessage(content=OCR_SYSTEM_PROMPT),
            HumanMessage(content=content_blocks),
        ]
    )
    if isinstance(response.content, str):
        raw_text = response.content
    elif isinstance(response.content, list):
        raw_text = "\n".join(
            b.get("text", "") if isinstance(b, dict) else str(b)
            for b in response.content
        )
    else:
        raw_text = str(response.content)

    if not raw_text.strip():
        logger.warning(
            "OCR model returned empty content. additional_kwargs=%s response_metadata=%s",
            getattr(response, "additional_kwargs", {}),
            getattr(response, "response_metadata", {}),
        )
        raise ValueError(
            "Multimodal OCR model returned empty content. "
            "Check VISION_MODEL_NAME / max_tokens / model vision support."
        )

    try:
        parsed = _extract_json(raw_text)
    except Exception:
        logger.warning("Failed to parse OCR JSON. Raw output (first 500 chars): %r", raw_text[:500])
        raise
    # Normalize multi-invoice output while keeping top-level fields/confidences backward compatible
    invoices_list = parsed.get("invoices")
    if isinstance(invoices_list, list) and len(invoices_list) > 0:
        first = invoices_list[0] or {}
        parsed["fields"] = first.get("fields") or {}
        parsed["confidences"] = first.get("confidences") or {}
    else:
        parsed.setdefault("fields", {})
        parsed.setdefault("confidences", {})
        parsed["invoices"] = [
            {
                "fields": parsed["fields"],
                "confidences": parsed["confidences"],
            }
        ]
    parsed["invoice_count"] = len(parsed["invoices"])
    parsed.setdefault("notes", "")
    parsed["model"] = settings.VISION_MODEL_NAME
    return parsed
