"""Mock Tax Service client — via AgentArts MCP Gateway (IAM-signed) or direct HTTP.

Gateway mode (``TAX_GATEWAY_MODE == 'gateway'``) invokes the AgentArts gateway
MCP target (``aa-einvoice-gateway-mock-tax``) using the official MCP protocol:

- ``initialize`` handshake negotiating protocol ``2025-03-26`` (returns a
  ``mcp-session-id``).
- ``tools/list`` to discover the target-prefixed tool name
  (``<gateway-target>_submitEinvoice``).
- ``tools/call`` with ``arguments={"body": <payload>}``.

Every request is signed with **V11-HMAC-SHA256** (the scheme the AgentArts
data-plane / gateway actually verifies — *not* the older V4 SDK-HMAC). The
signature must cover the ``host`` and ``x-sdk-content-sha256`` headers.
Credentials come from ``HW_ACCESS_KEY``/``HW_SECRET_KEY`` (falling back to the
shared OBS AK/SK). When the gateway is not used, submission falls back to a
direct HTTP POST to ``MOCK_TAX_URL``.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any
from urllib.parse import urlparse

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

# Kept for backwards compatibility / explicit override of the MCP session id.
_MCP_SESSION_ID = settings.AGENTARTS_MCP_SESSION_ID or ""


def _resolve_iam_credentials() -> tuple[str, str]:
    """IAM AK/SK for gateway signing; falls back to the shared OBS credentials."""
    ak = settings.HW_ACCESS_KEY or settings.OBS_AK
    sk = settings.HW_SECRET_KEY or settings.OBS_SK
    return ak, sk


def _sign_v11(
    method: str,
    url: str,
    headers: dict[str, str],
    ak: str,
    sk: str,
    region: str,
) -> dict[str, str]:
    """Sign a request with V11-HMAC-SHA256 (host + x-sdk-content-sha256 signed)."""
    from agentarts.sdk.utils.signer_v11 import V11Signer

    parsed = urlparse(url)
    signed_headers = dict(headers)
    signed_headers["host"] = parsed.netloc
    signed_headers["x-sdk-content-sha256"] = "UNSIGNED-PAYLOAD"
    signer = V11Signer(ak=ak, sk=sk, region_id=region)
    return signer.sign(method, parsed.path or "/", None, signed_headers)


def _iter_sse_json(text: str):
    for line in text.splitlines():
        line = line.strip()
        if not line.startswith("data:"):
            continue
        chunk = line[len("data:"):].strip()
        if not chunk or chunk == "[DONE]":
            continue
        try:
            yield json.loads(chunk)
        except json.JSONDecodeError:
            continue


def _parse_mcp_response(resp: httpx.Response) -> dict[str, Any]:
    """Return the JSON-RPC ``result`` from an MCP response (JSON or SSE)."""
    resp.raise_for_status()
    content_type = resp.headers.get("content-type", "")
    obj: Any = None
    if "text/event-stream" in content_type:
        for candidate in _iter_sse_json(resp.text):
            if isinstance(candidate, dict) and ("result" in candidate or "error" in candidate):
                obj = candidate  # keep the last complete JSON-RPC frame
    if obj is None:
        try:
            obj = resp.json()
        except Exception:  # noqa: BLE001
            match_re = _first_json(resp.text)
            obj = match_re

    if not isinstance(obj, dict):
        raise RuntimeError(f"Unexpected AgentArts gateway response: {resp.text[:200]}")
    if obj.get("error"):
        raise RuntimeError(f"AgentArts gateway error: {obj['error']}")

    result = obj.get("result", obj)
    if isinstance(result, dict) and result.get("isError"):
        raise RuntimeError(f"AgentArts gateway tool returned isError: {result}")
    return result if isinstance(result, dict) else {"result": result}


def _first_json(text: str) -> Any:
    import re

    match = re.search(r"\{.*\}", text, re.DOTALL)
    return json.loads(match.group()) if match else None


async def _mcp_call(
    client: httpx.AsyncClient,
    url: str,
    payload: dict[str, Any],
    ak: str,
    sk: str,
    region: str,
    session_id: str | None,
) -> tuple[dict[str, Any], str | None]:
    body = json.dumps(payload, separators=(",", ":"))
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
        "Mcp-Protocol-Version": settings.AGENTARTS_MCP_PROTOCOL_VERSION,
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    headers = _sign_v11("POST", url, headers, ak, sk, region)
    resp = await client.post(url, content=body.encode("utf-8"), headers=headers)
    return _parse_mcp_response(resp), resp.headers.get("mcp-session-id") or session_id


async def _discover_submit_tool(
    client: httpx.AsyncClient,
    url: str,
    ak: str,
    sk: str,
    region: str,
    session_id: str | None,
) -> tuple[str, dict[str, Any], str | None]:
    """Return (tool_name, input_schema, session_id) for the submit tool."""
    req = {"jsonrpc": "2.0", "id": "tools-list", "method": "tools/list", "params": {}}
    result, session_id = await _mcp_call(client, url, req, ak, sk, region, session_id)
    tools = result.get("tools") or []
    wanted = settings.AGENTARTS_GATEWAY_SUBMIT_TOOL  # e.g. "submitEinvoice"
    match = None
    for tool in tools:
        name = str(tool.get("name") or "")
        if name == wanted or name.endswith(f"_{wanted}"):
            match = tool
            break
    if not match:
        names = [t.get("name") for t in tools]
        raise RuntimeError(
            f"AgentArts gateway has no tool ending in '_{wanted}'. Tools: {names}"
        )
    return str(match.get("name")), (match.get("inputSchema") or {}), session_id


async def _submit_via_gateway(payload: dict[str, Any]) -> dict[str, Any]:
    ak, sk = _resolve_iam_credentials()
    if not ak or not sk:
        raise RuntimeError(
            "IAM AK/SK is not configured for signed AgentArts gateway calls; set "
            "HW_ACCESS_KEY/HW_SECRET_KEY (or OBS_AK/OBS_SK)."
        )
    url = settings.AGENTARTS_GATEWAY_URL
    region = settings.AGENTARTS_REGION

    async with httpx.AsyncClient(timeout=45.0) as client:
        # 1) MCP initialize handshake
        init = {
            "jsonrpc": "2.0",
            "id": "init",
            "method": "initialize",
            "params": {
                "protocolVersion": settings.AGENTARTS_MCP_PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "agentarts-einvoice-runtime", "version": settings.VERSION},
            },
        }
        _, session_id = await _mcp_call(
            client, url, init, ak, sk, region, _MCP_SESSION_ID or str(uuid.uuid4())
        )

        # 2) discover the target-prefixed submit tool
        tool_name, schema, session_id = await _discover_submit_tool(
            client, url, ak, sk, region, session_id
        )

        # 3) tools/call — OpenAPI targets expose the request body under "body"
        props = (schema or {}).get("properties") or {}
        arguments = {"body": payload} if "body" in props else payload
        call = {
            "jsonrpc": "2.0",
            "id": "call-tool-request",
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        result, _ = await _mcp_call(client, url, call, ak, sk, region, session_id)

    # Prefer structuredContent; otherwise parse the text content block.
    structured = result.get("structuredContent")
    if isinstance(structured, dict):
        return structured
    content = result.get("content")
    if isinstance(content, list):
        texts = [
            item.get("text", "")
            for item in content
            if isinstance(item, dict) and item.get("type") == "text"
        ]
        payload_text = "".join(texts).strip()
        if payload_text:
            try:
                parsed = json.loads(payload_text)
                return parsed if isinstance(parsed, dict) else {"result": parsed}
            except json.JSONDecodeError:
                return {"text": payload_text}
    return result


async def submit_einvoice(payload: dict[str, Any]) -> dict[str, Any]:
    """Submit a compliant e-invoice to the Mock Tax Service.

    Gateway mode uses the AgentArts MCP gateway target; otherwise posts directly
    to ``MOCK_TAX_URL``.
    """
    use_gateway = (
        settings.TAX_GATEWAY_MODE == "gateway" and bool(settings.AGENTARTS_GATEWAY_URL)
    )

    if use_gateway:
        logger.info(
            "Submitting e-invoice via agentarts-mcp-gateway (V11-signed MCP tools/call) -> %s",
            settings.AGENTARTS_GATEWAY_URL,
        )
        data = await _submit_via_gateway(payload)
        data["channel"] = "agentarts-mcp-gateway"
        return data

    url = f"{settings.MOCK_TAX_URL}/v1/einvoice/submit"
    logger.info("Submitting e-invoice via direct-http -> %s", url)
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
    data["channel"] = "direct-http"
    return data
