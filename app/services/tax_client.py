"""Mock Tax Service client (via AgentArts MCP Gateway or direct HTTP)."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


async def submit_einvoice(payload: dict[str, Any]) -> dict[str, Any]:
    """Submit a compliant e-invoice to Mock Tax Service.

    Uses AgentArts MCP Gateway endpoint when TAX_GATEWAY_MODE == 'gateway'
    and AGENTARTS_GATEWAY_URL is configured; otherwise calls MOCK_TAX_URL directly.
    """
    use_gateway = (
        settings.TAX_GATEWAY_MODE == "gateway" and bool(settings.AGENTARTS_GATEWAY_URL)
    )
    if use_gateway:
        url = f"{settings.AGENTARTS_GATEWAY_URL.rstrip('/')}/v1/einvoice/submit"
        channel = "agentarts-mcp-gateway"
    else:
        url = f"{settings.MOCK_TAX_URL}/v1/einvoice/submit"
        channel = "direct-http"

    logger.info("Submitting e-invoice via %s -> %s", channel, url)
    async with httpx.AsyncClient(timeout=20.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
        data["channel"] = channel
        return data
