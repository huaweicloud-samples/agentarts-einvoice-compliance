"""Idempotently provision Huawei Cloud AgentArts resources for the e-Invoice demo:
- MCP Gateway (aa-einvoice-gateway) + Mock Tax OpenAPI Target

Note on Runtime -> RDS (intranet):
No AgentArts VPC Ingress (inbound network) is created. A runtime reaches RDS
over the VPC private network through its own AgentArts runtime ``network_config``
(same VPC/subnet/security group) plus the RDS security-group rule that allows
tcp/5432 from the VPC CIDR. A VPC Ingress is only needed for *inbound* access to
the runtime from other VPC services, which this demo does not require.

Usage:
    python scripts/setup_agentarts.py --region cn-southwest-2 --mock-tax-url https://<ECS_IP>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any
from urllib.request import urlopen


def resolve_ak_sk() -> tuple[str, str]:
    """Resolve AK/SK with Terraform (HW_*) names first, then SDK/legacy aliases."""
    ak = (
        os.getenv("HW_ACCESS_KEY")
        or os.getenv("HUAWEICLOUD_SDK_AK")
        or os.getenv("CLOUD_SDK_AK")
        or ""
    )
    sk = (
        os.getenv("HW_SECRET_KEY")
        or os.getenv("HUAWEICLOUD_SDK_SK")
        or os.getenv("CLOUD_SDK_SK")
        or ""
    )
    return ak, sk


def _normalize_openapi_payload(payload: str, base_url: str) -> str:
    """Keep the spec compatible with AgentArts OpenAPI target parsing.

    FastAPI emits OpenAPI 3.1.0 by default, while the AgentArts gateway
    expects OpenAPI 3.0.x. Add a single server entry when the spec has none.
    """
    try:
        spec = json.loads(payload)
    except json.JSONDecodeError:
        return payload
    if not isinstance(spec, dict):
        return payload
    version = str(spec.get("openapi") or "")
    if version.startswith("3.1"):
        spec["openapi"] = "3.0.3"
        spec.pop("jsonSchemaDialect", None)
        spec = _downconvert_31_schema(spec)

    server_url = base_url.rstrip("/")
    if not server_url.startswith("https://"):
        raise ValueError(
            "AgentArts OpenAPI Target requires an HTTPS servers URL; "
            f"got {server_url!r}"
        )
    # AgentArts requires exactly one static HTTPS server URL.
    spec["servers"] = [{"url": server_url}]
    _ensure_operation_ids(spec)
    return json.dumps(spec, ensure_ascii=False)


def _ensure_operation_ids(spec: dict[str, Any]) -> None:
    """Give every operation a short, unique, tool-name-safe operationId."""
    preferred = {
        ("get", "/health"): "health",
        ("post", "/v1/einvoice/submit"): "submitEinvoice",
        ("get", "/v1/einvoice/{uin}"): "getReceipt",
    }
    used: set[str] = set()
    for path, path_item in (spec.get("paths") or {}).items():
        if not isinstance(path_item, dict):
            continue
        for method, operation in path_item.items():
            if method.lower() not in {
                "get", "post", "put", "delete", "patch", "head", "options"
            } or not isinstance(operation, dict):
                continue
            op_id = preferred.get((method.lower(), path))
            if not op_id:
                parts = [
                    part.strip("{}")
                    for part in path.replace("{", "").replace("}", "").split("/")
                    if part
                ]
                candidate = method.lower() + "".join(
                    part[:1].upper() + part[1:] for part in parts
                )
                op_id = "".join(
                    ch for ch in candidate if ch.isalnum() or ch in "_-"
                ) or f"{method.lower()}Operation"
                if op_id[0].isdigit():
                    op_id = f"op{op_id}"
            base = op_id
            suffix = 2
            while op_id in used:
                op_id = f"{base}{suffix}"
                suffix += 1
            used.add(op_id)
            operation["operationId"] = op_id[:64]


def _downconvert_31_schema(node: Any) -> Any:
    """Convert OpenAPI 3.1 nullable/type-list schemas to 3.0-compatible forms."""
    if isinstance(node, list):
        return [_downconvert_31_schema(item) for item in node]
    if not isinstance(node, dict):
        return node

    for key, value in list(node.items()):
        if key == "anyOf" and isinstance(value, list):
            non_null = [
                _downconvert_31_schema(item)
                for item in value
                if not (isinstance(item, dict) and item.get("type") == "null")
            ]
            had_null = len(non_null) != len(value)
            if had_null:
                if len(non_null) == 1 and isinstance(non_null[0], dict):
                    merged = dict(non_null[0])
                    merged.update({k: v for k, v in node.items() if k != "anyOf"})
                    merged["nullable"] = True
                    node.clear()
                    node.update(_downconvert_31_schema(merged))
                    return node
                node["anyOf"] = non_null
                node["nullable"] = True
        elif key == "type" and isinstance(value, list):
            non_null_types = [t for t in value if t != "null"]
            if non_null_types:
                node["type"] = non_null_types[0] if len(non_null_types) == 1 else non_null_types
                if len(non_null_types) != len(value):
                    node["nullable"] = True
            else:
                node.pop("type", None)
                node["nullable"] = True
        else:
            node[key] = _downconvert_31_schema(value)
    return node


def ensure_mcp_gateway(name: str, mock_tax_url: str) -> dict[str, str]:
    from agentarts.sdk.gateway import GatewayClient

    gw_client = GatewayClient()
    gateways = gw_client.list_gateways(limit=100).data.get("gateways", [])
    gw_id = ""
    gw_url = ""
    for g in gateways:
        if g.get("name") == name:
            gw_id = str(g.get("gateway_id") or g.get("id") or "")
            gw_url = str(g.get("gateway_url") or g.get("url") or "")
            print(f"[AgentArts] Gateway already exists: {name} ({gw_id})")
            break

    if not gw_id:
        created = gw_client.create_gateway(name=name)
        data = created.data if hasattr(created, "data") else created
        gw_id = str(data.get("gateway_id") or data.get("id") or "")
        gw_url = str(data.get("gateway_url") or data.get("url") or "")
        print(f"[AgentArts] Created Gateway: {name} ({gw_id})")

    target_name = f"{name}-mock-tax"
    targets = gw_client.list_gateway_targets(gateway_id=gw_id, limit=100).data.get("targets", [])
    if not any(t.get("name") == target_name for t in targets):
        openapi_url = f"{mock_tax_url.rstrip('/')}/openapi.json"
        with urlopen(openapi_url, timeout=20) as resp:  # noqa: S310
            openapi_payload = resp.read().decode("utf-8")
        openapi_payload = _normalize_openapi_payload(openapi_payload, mock_tax_url)
        created_target = gw_client.create_gateway_target(
            gateway_id=gw_id,
            name=target_name,
            target_configuration={"openapi": {"payload": openapi_payload}},
        )
        if not created_target.success:
            raise RuntimeError(
                f"CreateCoreGatewayTarget failed: {created_target.error}"
            )
        print(f"[AgentArts] Registered MCP target '{target_name}' -> {openapi_url}")
    else:
        print(f"[AgentArts] MCP target already exists: {target_name}")

    return {"name": name, "id": gw_id, "url": gw_url}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--region", default=os.getenv("AGENTARTS_REGION", "cn-southwest-2"))
    parser.add_argument(
        "--gw-name", default=os.getenv("AGENTARTS_GATEWAY_NAME", "aa-einvoice-gateway")
    )
    parser.add_argument("--mock-tax-url", default=os.getenv("MOCK_TAX_URL", ""))
    args = parser.parse_args()

    os.environ["HUAWEICLOUD_SDK_REGION"] = args.region
    ak, sk = resolve_ak_sk()
    if ak:
        os.environ["HUAWEICLOUD_SDK_AK"] = ak
    if sk:
        os.environ["HUAWEICLOUD_SDK_SK"] = sk
    result: dict[str, object] = {"region": args.region}

    if args.mock_tax_url:
        try:
            result["gateway"] = ensure_mcp_gateway(args.gw_name, args.mock_tax_url)
        except Exception as exc:
            print(f"[WARN] MCP Gateway provisioning failed: {exc}", file=sys.stderr)

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
