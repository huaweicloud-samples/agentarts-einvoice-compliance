"""Idempotently provision Huawei Cloud AgentArts resources for e-Invoice demo:
- MCP Gateway (aa-einvoice-gateway) + Mock Tax OpenAPI Target
- VPC Inbound Network / Ingress (aa-einvoice-ingress) bound to the Terraform subnet

Usage:
    python scripts/setup_agentarts.py --region cn-southwest-2 --mock-tax-url http://<ECS_IP>:8005 \
        --vpc-id <VPC_ID> --subnet-id <SUBNET_ID>
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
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


class IngressClient:
    """Thin wrapper around the official Huawei Cloud AgentArts Python SDK."""

    def __init__(self, region: str) -> None:
        from huaweicloudsdkagentarts.v1 import AgentArtsClient
        from huaweicloudsdkagentarts.v1.region.agentarts_region import AgentArtsRegion
        from huaweicloudsdkcore.auth.credentials import BasicCredentials

        ak, sk = resolve_ak_sk()
        credentials = BasicCredentials(ak, sk)
        self._client = (
            AgentArtsClient.new_builder()
            .with_credentials(credentials)
            .with_region(AgentArtsRegion.value_of(region))
            .build()
        )

    def list_ingresses(self, name: str | None = None) -> list[dict[str, Any]]:
        from huaweicloudsdkagentarts.v1 import ListCoreIngressesRequest

        request = ListCoreIngressesRequest(limit=100)
        if name:
            request.name = name
        response = self._client.list_core_ingresses(request)
        return [item.to_dict() for item in (response.items or [])]

    def get_ingress(self, ingress_id: str) -> dict[str, Any]:
        from huaweicloudsdkagentarts.v1 import ShowCoreIngressRequest

        request = ShowCoreIngressRequest(ingress_id=ingress_id)
        response = self._client.show_core_ingress(request)
        return response.to_dict()

    def create_ingress(
        self, name: str, description: str, vpc_id: str, subnet_id: str
    ) -> dict[str, Any]:
        from huaweicloudsdkagentarts.v1 import (
            CoreIngressVpcConfig,
            CreateCoreIngressRequest,
            CreateIngressRequestBody,
        )

        body = CreateIngressRequestBody(
            name=name,
            description=description,
            enable_public_network=True,
            vpc=CoreIngressVpcConfig(vpc_id=vpc_id, subnet_id=subnet_id),
        )
        request = CreateCoreIngressRequest(body=body)
        response = self._client.create_core_ingress(request)
        return response.to_dict()

    def update_ingress(
        self,
        ingress_id: str,
        description: str | None = None,
        enable_public_network: bool | None = None,
    ) -> dict[str, Any]:
        from huaweicloudsdkagentarts.v1 import (
            UpdateCoreIngressRequest,
            UpdateIngressRequestBody,
        )

        body = UpdateIngressRequestBody(
            description=description,
            enable_public_network=enable_public_network,
        )
        response = self._client.update_core_ingress(
            UpdateCoreIngressRequest(ingress_id=ingress_id, body=body)
        )
        return response.to_dict()

    def delete_ingress(self, ingress_id: str) -> None:
        from huaweicloudsdkagentarts.v1 import DeleteCoreIngressRequest

        self._client.delete_core_ingress(
            DeleteCoreIngressRequest(ingress_id=ingress_id)
        )


def _ingress_result(detail: dict[str, Any], vpc_id: str) -> dict[str, str]:
    vpc_cfg = detail.get("vpc") if isinstance(detail.get("vpc"), dict) else {}
    return {
        "name": str(detail.get("name") or ""),
        "id": str(detail.get("id") or ""),
        "status": str(detail.get("status") or ""),
        "vpc_id": vpc_id,
        "subnet_id": str(vpc_cfg.get("subnet_id") or ""),
        "private_ip": str(vpc_cfg.get("ip_address") or ""),
        "private_domain": str(vpc_cfg.get("default_private_zone_domain_name") or ""),
        "public_domain": str(detail.get("public_domain_name") or ""),
    }


def _wait_ingress_active(
    client: IngressClient,
    ingress_id: str,
    timeout_seconds: int = 300,
    interval_seconds: int = 5,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    detail: dict[str, Any] = {}
    while True:
        detail = client.get_ingress(ingress_id)
        status = str(detail.get("status") or "")
        vpc_status = str((detail.get("vpc") or {}).get("status") or "")
        if status == "ACTIVE" and vpc_status in ("", "ACTIVE"):
            return detail
        if status in ("FAILED", "DELETE_FAILED", "UPDATE_FAILED") or vpc_status == "FAILED":
            raise RuntimeError(
                f"Ingress {ingress_id} failed: status={status or 'UNKNOWN'}, "
                f"vpc_status={vpc_status or 'UNKNOWN'}"
            )
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"Timed out waiting for ingress {ingress_id} to become ACTIVE "
                f"(last status={status or 'UNKNOWN'}, vpc_status={vpc_status or 'UNKNOWN'})"
            )
        time.sleep(interval_seconds)


def ensure_ingress(
    name: str, vpc_id: str, subnet_id: str, region: str
) -> dict[str, str]:
    """Create (or reuse) the VPC ingress associated with the Terraform subnet."""
    client = IngressClient(region)
    items = client.list_ingresses(name=name)
    existing = next((item for item in items if item.get("name") == name), None)

    if existing:
        ingress_id = str(existing.get("id") or "")
        detail = existing
        if not detail.get("vpc"):
            detail = client.get_ingress(ingress_id)
        existing_subnet = str((detail.get("vpc") or {}).get("subnet_id") or "")
        if existing_subnet and existing_subnet != subnet_id:
            raise RuntimeError(
                f"Ingress '{name}' ({ingress_id}) is already bound to subnet "
                f"{existing_subnet}, expected {subnet_id}; subnet binding is immutable"
            )
        if not detail.get("enable_public_network"):
            client.update_ingress(ingress_id, enable_public_network=True)
            print(f"[AgentArts] Enabled public access on existing Ingress: {name} ({ingress_id})")
        detail = _wait_ingress_active(client, ingress_id)
        print(f"[AgentArts] Ingress already exists: {name} ({ingress_id})")
    else:
        created = client.create_ingress(
            name=name,
            description="VPC ingress for e-Invoice AgentArts Runtime to access RDS over intranet",
            vpc_id=vpc_id,
            subnet_id=subnet_id,
        )
        ingress_id = str(created.get("id") or "")
        if not ingress_id:
            raise RuntimeError(f"CreateCoreIngress returned no id: {created}")
        print(f"[AgentArts] Created Ingress: {name} ({ingress_id})")
        detail = _wait_ingress_active(client, ingress_id)

    result = _ingress_result(detail, vpc_id)
    print(
        f"[AgentArts] Ingress ACTIVE: {name} ({ingress_id}), "
        f"subnet={result['subnet_id']}, public_domain={result['public_domain'] or '-'}, "
        f"private_domain={result['private_domain'] or '-'}"
    )
    return result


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
    parser.add_argument(
        "--ingress-name",
        default=os.getenv("AGENTARTS_INGRESS_NAME", "aa-einvoice-ingress"),
    )
    parser.add_argument("--vpc-id", default=os.getenv("VPC_ID", ""))
    parser.add_argument("--subnet-id", default=os.getenv("SUBNET_ID", ""))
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

    if args.vpc_id and args.subnet_id:
        try:
            result["ingress"] = ensure_ingress(
                args.ingress_name, args.vpc_id, args.subnet_id, args.region
            )
        except Exception as exc:
            print(f"[WARN] VPC Ingress provisioning failed: {exc}", file=sys.stderr)
    elif args.vpc_id or args.subnet_id:
        print(
            "[WARN] Both --vpc-id and --subnet-id are required to provision VPC Ingress; skipping.",
            file=sys.stderr,
        )

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
