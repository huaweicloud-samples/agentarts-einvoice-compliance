# e-Invoice Compliance Pipeline Demo (AgentArts)

English | [简体中文](README.zh-CN.md)

An e-Invoice compliance pipeline demo built with **FastAPI + a fixed LangGraph workflow + Multimodal LLM OCR + a Vue 3 compliance workbench**. It targets APAC e-Invoice scenarios such as Malaysia MyInvois, Singapore InvoiceNow / PINT-SG, and Vietnam Hóa đơn điện tử, integrated with Huawei Cloud **AgentArts** (MCP Gateway), **OBS**, **RDS PostgreSQL**, and an **ECS-hosted Mock Tax Service**.

## Key Features

- **Multimodal LLM OCR**: Uses ModelArts MaaS `deepseek-v4.1-flash` by default via an OpenAI-compatible Vision API. Supports images and PDFs (converted to PNG), requires no local OCR, and outputs structured fields, per-field confidence scores, and multi-invoice extraction.
- **Fixed LangGraph workflow (interruptible / resumable)**:
  `upload_and_archive` → `multimodal_ocr` → (`human_review` via `interrupt()` when confidence `< 0.85`) → `validate_compliance` → (if compliant) `submit_to_tax` → `persist_audit`. Workflow state is persisted by `AsyncPostgresSaver`.
- **Deterministic compliance checks in Agent Runtime**: The rule engine uses only the Python standard library and runs directly in the Agent Runtime without a code-interpreter sandbox.
- **Five compliance rules**:

  | Rule | Name                         | Description                                                                                           |
  | ---- | ---------------------------- | ----------------------------------------------------------------------------------------------------- |
  | R01  | Required Fields Completeness | Verifies all mandatory fields (invoice number, issue date, supplier/buyer, amounts, etc.) are present |
  | R02  | Tax ID Format (MY/SG/VN)     | Validates TIN / UEN / MST and GST/SST registration number formats per country                         |
  | R03  | Amount Reconciliation        | Checks `subtotal + tax_amount == total_amount` and returns discrepancy and fix suggestions            |
  | R04  | Tax Rate Sanity Check        | Ensures the effective tax rate falls within the 0%–25% range                                          |
  | R05  | Duplicate Invoice Detection  | Compares against previously submitted invoice numbers to block duplicates                             |

- **Non-chat compliance workbench**: Original image/PDF preview, one-click sample demos, live pipeline progress, OCR confidence badges, violation discrepancy and fix suggestions, manual confirmation / field editing for re-validation, UIN receipt card, and an audit event timeline. The UI is bilingual (English / 简体中文) with an in-app language switch, and health/status is loaded on demand (no continuous health polling).
- **Audit & storage**: Original files and JSON compliance reports are archived to local `storage/` and automatically mirrored to a private OBS bucket when configured. Every run records `AuditEvent` audit trails.
- **Pay-per-use cloud deployment**: Terraform defaults to `region = "cn-southwest-2"` and `enable_rds = true`, provisioning VPC/subnet/security group, a private OBS bucket, ECS (cloud-init deploying `mock-tax` on `:8005` behind Nginx + certbot HTTPS), RDS PostgreSQL, and a NAT gateway for AgentArts Runtime VPC egress. Scripts register the AgentArts MCP Gateway/OpenAPI target; `deploy.sh` also builds and deploys the AgentArts Runtime via the AgentArts SDK, and the Runtime reaches RDS over the VPC private network (no VPC Ingress is created).

## Architecture & Workflow

```mermaid
flowchart TB
    FE["Vue 3 Compliance Workbench (:5173)<br/>Upload/Samples · Progress · Preview · Review · Audit"]
    FE -->|"/api (Vite proxy)"| API

    subgraph API["FastAPI Backend (:8123) — LangGraph StateGraph / AsyncPostgresSaver"]
        direction TB
        ROUTERS["Routers"] --> U["upload_and_archive"]
        U --> O["multimodal_ocr"]
        O -->|"confidence &lt; 0.85"| H["human_review"]
        O -->|"confidence &ge; 0.85"| V["validate_compliance<br/>(R01–R05, Agent Runtime)"]
        H --> V
        V -->|"passed_compliance = true"| T["submit_to_tax"]
        V -->|"passed_compliance = false"| P["persist_audit"]
        T --> P
        ROUTERS --> DB[("PostgreSQL (Local / RDS)")]
        ROUTERS --> ST["StorageService<br/>local storage/ + Huawei Cloud OBS"]
    end

    API -->|"Vision API"| MAAS["ModelArts MaaS"]
    API -->|"direct / AgentArts MCP Gateway"| TAX["Mock Tax Service (:8005)<br/>Local or ECS"]
```

## Quick Start (Local)

Prerequisites: Python 3.13+, [uv](https://docs.astral.sh/uv/), Node.js / npm, and Docker (for the local PostgreSQL container; otherwise use an existing PostgreSQL or `--no-pg`).

```bash
# 1. Prepare environment variables
cp .env.example .env
# Fill in VISION_MODEL_API_KEY, POSTGRES_* (and optional OBS_* / AgentArts settings)

# 2. One-command start: local mock-tax (:8005) + backend (:8123) + frontend (:5173)
#    On first run it creates the PostgreSQL container and generates sample invoices
./scripts/start.sh --local-tax
```

Once started, open:

- Workbench: http://localhost:5173
- Backend health check: http://localhost:8123/api/health
- Mock Tax Service: http://localhost:8005/health

Common `start.sh` flags:

- `--local-tax`: also start the local Mock Tax Service on port 8005.
- `--no-pg`: skip starting the local PostgreSQL container (use when connecting to an external/cloud database).

To run only the backend: `uv run python main.py`.

## Samples & Demo Scenarios

`samples/` provides four demo samples (the last three can be generated by `samples/generate_samples.py`):

| sample_id          | Scenario                                                    | Expected Outcome                                                       |
| ------------------ | ----------------------------------------------------------- | ---------------------------------------------------------------------- |
| `example`          | Database example invoice (Vietnam CÔNG TY TNHH VẬN TẢI CIV) | OCR → (human review if low confidence) → compliance validation         |
| `compliant`        | Compliant invoice: $1,000 + $60 = $1,060                    | PASS → submit to tax authority → UIN receipt                           |
| `invalid_math_tax` | Missing GST No. and mismatched amounts ($190 diff)          | BLOCKED (R02, R03) → show discrepancy & fix suggestions, no submission |
| `blurry_low_conf`  | Blurry image causing OCR confidence < 0.85                  | PAUSE → human confirmation → resume validation                         |

Run rule unit tests:

```bash
uv run pytest
```

## Environment Variables

See `.env.example` for the full template. Main settings:

| Category  | Variable                                                                 | Default / Description                                                   |
| --------- | ------------------------------------------------------------------------ | ----------------------------------------------------------------------- |
| Server    | `FASTAPI_HOST` / `FASTAPI_PORT` / `API_PREFIX`                           | `0.0.0.0` / `8123` / `/api`                                             |
| Database  | `POSTGRES_HOST` / `PORT` / `DB` / `USER` / `PASSWORD`, or `DATABASE_URL` | Local default `127.0.0.1:5432/einvoice`                                 |
| Vision    | `VISION_MODEL_NAME`                                                      | `deepseek-v4.1-flash`                                                   |
| Vision    | `VISION_MODEL_BASE_URL`                                                  | `https://api.modelarts-maas.com/v2`                                     |
| Vision    | `VISION_MODEL_API_KEY`                                                   | **Required**, model API key                                             |
| Vision    | `VISION_MODEL_MAX_TOKENS` / `OCR_CONFIDENCE_THRESHOLD`                   | `32768` / `0.85`                                                        |
| Storage   | `STORAGE_DIR`                                                            | `storage` (local fallback directory)                                    |
| Storage   | `OBS_ENDPOINT` / `OBS_BUCKET` / `OBS_AK` / `OBS_SK`                      | OBS sync enabled when all are configured                                |
| AgentArts | `AGENTARTS_REGION` / `AGENTARTS_GATEWAY_NAME` / `AGENTARTS_GATEWAY_URL` | `cn-southwest-2` / `aa-einvoice-gateway` / (empty)                                              |
| Runtime   | `AGENTARTS_RUNTIME_BASE_URL` / `AGENTARTS_RUNTIME_NAME` / `AGENTARTS_RUNTIME_API_KEY` | AgentArts runtime access gateway / `aa-einvoice-compliance` / API Key for local proxy             |
| Tax       | `TAX_GATEWAY_MODE`                                                       | `direct` (call `MOCK_TAX_URL`) or `gateway` (via AgentArts MCP Gateway) |
| Tax       | `MOCK_TAX_URL`                                                           | `http://127.0.0.1:8005`                                                 |
| IAM       | `HW_ACCESS_KEY` / `HW_SECRET_KEY` / `HW_REGION_NAME`                     | Same as Terraform provider; legacy `HUAWEICLOUD_SDK_AK` / `SK` / `REGION` also supported |

## AK/SK Required IAM Permissions

The same AK/SK is used by Terraform, the `agentarts` CLI/SDK, and the application OBS client. For a disposable demo account, grant the corresponding service-level FullAccess/Administrator policies; for production, use the least-privilege action families below.

| Area | Required permissions / examples |
| --- | --- |
| VPC / EIP / NAT | `vpc:vpcs:*`, `vpc:subnets:*`, `vpc:securityGroups:*`, `vpc:securityGroupRules:*`, `vpc:routeTables:*`, `vpc:publicIps:*`, `vpc:bandwidths:*`, `nat:natGateways:*`, `nat:snatRules:*` |
| ECS / IMS / EVS | `ecs:servers:*`, `ecs:serverInterfaces:*`, `ecs:serverKeypairs:*`, `evs:volumes:*`, `ims:images:list` |
| RDS | `rds:instance:*` (create/delete PostgreSQL instance and storage) |
| OBS | `obs:bucket:*`, `obs:object:*` (create/delete bucket, put/get/list/delete objects) |
| SWR | `swr:namespace:*`, `swr:repo:*`, `swr:repo:upload`, `swr:repo:download` (create repository and push/pull the runtime image) |
| AgentArts | `agentarts:gateway:*`, `agentarts:runtime:*` (verify against the AgentArts docs — this action prefix is not present in the current IAM system-policy catalog); runtime deployment also needs `AgentArtsCoreRunFullAccessPolicy` and SWR write access |
| IAM | `iam:agencies:createV5`, `iam:agencies:pass` for the AgentArts runtime execution agency |

Notes:

- The model API key (`VISION_MODEL_API_KEY`) is a ModelArts MaaS credential and is separate from the IAM AK/SK.
- The AK/SK must be allowed to read Terraform state resources and to call the AgentArts control plane and data plane.
- Exact IAM action names can vary by region/console version; verify with the IAM policy simulator before production use.
- For quick demo setup, the account owner/administrator can grant the corresponding service FullAccess policies plus `AgentArtsCoreRunFullAccessPolicy`.

## Cloud Deployment & Cleanup

Prerequisites: Terraform ≥ 1.5, Huawei Cloud credentials configured. (`deploy.sh` runs `terraform init` automatically.)

```bash
# Huawei Cloud credentials (or use HW_ACCESS_KEY / HW_SECRET_KEY)
export HUAWEICLOUD_SDK_AK="your-ak"
export HUAWEICLOUD_SDK_SK="your-sk"
export HUAWEICLOUD_SDK_REGION="cn-southwest-2"

# Deploy VPC/OBS/ECS mock-tax/RDS + NAT, register the AgentArts MCP Gateway
# target, then build/push the runtime image and create the AgentArts Runtime
./scripts/deploy.sh
./scripts/start_cloud_frontend.sh   # local frontend against cloud runtime (API Key)

# Outputs are written to .env.cloud (OBS, MOCK_TAX_URL, RDS_HOST, etc.)

# Clean up in reverse order: delete AgentArts Runtime/gateway/target, destroy Terraform resources (including NAT), then remove leftover local files (.env.cloud, .agentarts_config.yaml, terraform state/logs)
./scripts/destroy.sh
```

`destroy.sh` also removes leftover local files produced by the deployment: `.env.cloud`, `.agentarts_config.yaml` (contains secrets), the Terraform state files, and `logs/terraform-*` (init/plan/apply/destroy logs and saved plans). For a deeper clean, pass `CLEAN_LOGS=1` (all of `logs/`), `CLEAN_STORAGE=1` (local `storage/` data), and/or `CLEAN_FRONTEND_DIST=1` (`frontend/dist/`).

Terraform variables (`infra/terraform/variables.tf` / `terraform.tfvars.example`):

- `region` (default `cn-southwest-2`), `project_prefix` (default `sac-demo-einvoice`)
- `enable_rds` (default `true`), `rds_flavor`, `rds_storage_gb`, `rds_password`
- `ecs_flavor_id` (default `s6.medium.2`), `ecs_image_name` (default `Ubuntu 22.04 server 64bit`)
- `mock_tax_source_b64` (injected automatically by `deploy.sh`)

`scripts/setup_agentarts.py` only registers the AgentArts MCP Gateway / Mock Tax OpenAPI target; it no longer creates an AgentArts VPC Ingress. The runtime reaches RDS over the VPC private network using its own `network_config` (same VPC/subnet/security group) together with the RDS security-group rule that allows tcp/5432 from the VPC CIDR (`infra/terraform/main.tf`, `allow_pg_vpc`). A VPC Ingress is only needed for inbound access to the runtime from other VPC services, which this demo does not require.

The Mock Tax ECS is exposed through Nginx + certbot as `https://<public-ip>` (ports 80/443), because AgentArts OpenAPI targets require a single static HTTPS `servers` URL. It uses Let's Encrypt short-lived IP address certificates (Certbot >= 5.4, renewed daily), so no domain name or ICP filing is required. `setup_agentarts.py` also down-converts FastAPI OpenAPI 3.1 output to 3.0.3 and gives every operation a short unique `operationId`.

### AgentArts Runtime deployment (SDK)

Terraform also creates the runtime outbound network path: EIP + NAT gateway + SNAT rule + default route (`0.0.0.0/0 -> NAT`), so an AgentArts Runtime in this VPC can reach ModelArts MaaS and the Mock Tax HTTPS endpoint.

`./scripts/deploy.sh` now deploys the runtime automatically as its final step (no separate manual `agentarts launch` needed):

1. `scripts/gen_agentarts_config.py` regenerates `.agentarts_config.yaml` from the *current* `terraform output` + `.env.cloud` + `.env` (VPC/subnet/security group, RDS host, OBS bucket, Mock Tax URL). This keeps the runtime wired to the resources Terraform just created. The file is gitignored because it contains secrets (DB password, API key).
2. `agentarts launch` builds the runtime image, pushes it to SWR, and creates/updates the `aa-einvoice-compliance` runtime.

Key `.agentarts_config.yaml` settings:

- `invoke_config.port: 8080`, `url_match_type: PREFIX_MATCH`
- `network_config: VPC` (same VPC/subnet/security group as Terraform) — this is what gives the runtime intranet access to RDS; `POSTGRES_HOST` = `terraform output rds_host`, `POSTGRES_DB` = `einvoice` (deploy.sh creates this DB owned by `root`, since the RDS-default `postgres` DB is owned by `rdsAdmin` and PostgreSQL 15 blocks table creation in its `public` schema), and the RDS security group allows tcp/5432 from the VPC CIDR
- `identity_configuration: API_KEY` (key = `AGENTARTS_RUNTIME_API_KEY` from `.env`)
- environment variables from `.env` (`POSTGRES_*`, `OBS_*`, `VISION_MODEL_*`, `MOCK_TAX_URL=https://<EIP>`)

Runtime-deploy knobs (environment variables for `deploy.sh`):

- `DEPLOY_RUNTIME=0` — skip the runtime deploy step (infra + gateway only).
- `RUNTIME_ARCH=x86_64|arm64` — target arch for the image. Defaults to the build host arch (native, fast, no QEMU). Both are supported by the AgentArts backend.
- `RUNTIME_SKIP_BUILD=1` — reuse the image already referenced by `runtime.artifact_source.url` (requires it to be set) instead of rebuilding.

Manual equivalent (if you edit the runtime config by hand):

```bash
source .env
export HUAWEICLOUD_SDK_AK=... HUAWEICLOUD_SDK_SK=...
python scripts/gen_agentarts_config.py            # (re)derive config from current infra
export DOCKER_DEFAULT_PLATFORM=linux/amd64        # match RUNTIME_ARCH
export BUILDKIT_USE_OCI_MEDIA_TYPES=0             # Docker 27+ with SWR basic
uv run agentarts launch --agent aa-einvoice-compliance --description "e-Invoice Compliance Pipeline runtime"
```

Use `agentarts invoke ... --bearer-token <API_KEY>` to test the runtime, or check `curl -s $AGENTARTS_RUNTIME_BASE_URL/runtimes/aa-einvoice-compliance/invocations/api/health -H "Authorization: Bearer $AGENTARTS_RUNTIME_API_KEY"`.

> Important: if `runtime.artifact_source.url` is non-null, `agentarts launch` reuses that image and skips rebuilding. `scripts/gen_agentarts_config.py` writes `null` so each `deploy.sh` rebuilds from the current source.

> After deploying a new runtime **version**, restart `./scripts/start_cloud_frontend.sh` so the local proxy creates a fresh session bound to the new version. An old proxy session can stay pinned to the previous runtime version (e.g. still `direct` after switching to `gateway`), which shows up as an unexpected `channel` (such as `direct-http`).

### Calling the gateway target (IAM auth)

The MCP Gateway is created with `authorizer_type=iam`. `scripts/gen_agentarts_config.py` injects `TAX_GATEWAY_MODE=gateway`, the discovered `AGENTARTS_GATEWAY_URL` (the gateway MCP endpoint `https://<gw>-defaultgw-…/mcp`), and `AGENTARTS_MCP_PROTOCOL_VERSION=2025-03-26` into the runtime, so tax submissions go through the gateway target by default (set `CLOUD_TAX_GATEWAY_MODE=direct` to bypass). Provide IAM `HW_ACCESS_KEY`/`HW_SECRET_KEY` (the runtime falls back to `OBS_AK`/`OBS_SK`).

`app/services/tax_client.py` follows the real AgentArts MCP gateway contract:

- **V11-HMAC-SHA256** signing (from `agentarts.sdk.utils.signer_v11`), with the `host` and `x-sdk-content-sha256: UNSIGNED-PAYLOAD` headers included in the signature. (The older V4 `SDK-HMAC-SHA256` signer is rejected by the gateway with `401 Authentication failed`.)
- MCP `initialize` handshake (protocol `2025-03-26`) to obtain an `mcp-session-id`, then `tools/list` to discover the target-prefixed tool `<gateway-target>_submitEinvoice`, then `tools/call` with `arguments={"body": <payload>}`.
- The audit event's `channel` is reported as `agentarts-mcp-gateway`, which is how you confirm the submission actually traversed the gateway target.

## Cloud Deployment Cost Estimate

| Resource | Terraform default / specification | Billing mode | On-demand price |
| --- | --- | --- | --- |
| ECS (Mock Tax Service) | `s6.medium.2` (1 vCPU, 2 GB RAM, Linux, 40 GB system disk) | On-demand | USD 0.02/hour (includes 40 GB system disk) |
| RDS PostgreSQL | `rds.pg.n1.large.2` (2 vCPU, 4 GB RAM, single instance, SSD cloud disk) | On-demand | USD 0.049/hour |
| RDS storage | CLOUDSSD 40 GB (Terraform `rds_storage_gb` default); reference EVS GPSSD | On-demand | USD 0.00013/GB/hour (reference) |
| EIP bandwidth | Dynamic BGP `5_bgp`, traffic billing (Terraform size 5 Mbit/s, `charge_mode = "traffic"`) | On-demand | USD 0.123/GB upstream traffic; downstream USD 0 |
| NAT gateway | Small (`spec = 1`), EIP with 5 Mbit/s traffic billing | On-demand | USD 1.829/day + EIP traffic |
| OBS | Private bucket, standard storage | On-demand | Storage USD 0.0000206/GB/month; PUT/GET USD 0.001 per 10,000 requests; external download from USD 0.038/GB |

Notes:

- **Not included**: ModelArts MaaS `deepseek-v4.1-flash` token/vision inference fees, AgentArts service fees, internet traffic outside the listed products, and snapshot/backup charges.
- The ECS price reference includes a 40 GB system disk; the RDS storage line is a disk-price reference and may differ from the RDS storage rate shown on the final bill.
- For a short demo, run `./scripts/deploy.sh` to create pay-per-use resources, then `./scripts/destroy.sh` immediately after use to avoid ongoing charges.
- To skip RDS and reuse an existing PostgreSQL instance, set `enable_rds = false` via Terraform variables.
