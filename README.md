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

- **Non-chat compliance workbench**: Original image/PDF preview, one-click sample demos, live pipeline progress, OCR confidence badges, violation discrepancy and fix suggestions, manual confirmation / field editing for re-validation, UIN receipt card, and an audit event timeline.
- **Audit & storage**: Original files and JSON compliance reports are archived to local `storage/` and automatically mirrored to a private OBS bucket when configured. Every run records `AuditEvent` audit trails.
- **Pay-per-use cloud deployment**: Terraform defaults to `region = "cn-southwest-2"` and `enable_rds = true`, provisioning VPC/subnet/security group, a private OBS bucket, ECS (cloud-init deploying `mock-tax` on `:8005` behind Nginx + certbot HTTPS), RDS PostgreSQL, and a NAT gateway for AgentArts Runtime VPC egress. Scripts register the AgentArts MCP Gateway/OpenAPI target and VPC ingress; the AgentArts Runtime itself is deployed with the AgentArts SDK CLI.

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
| AgentArts | `AGENTARTS_REGION` / `AGENTARTS_GATEWAY_NAME` / `AGENTARTS_GATEWAY_URL` / `AGENTARTS_INGRESS_NAME` | `cn-southwest-2` / `aa-einvoice-gateway` / `aa-einvoice-ingress`                                |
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

# Deploy VPC/OBS/ECS mock-tax/RDS + NAT + register AgentArts MCP Gateway target and VPC Ingress
./scripts/deploy.sh
./scripts/start_cloud_frontend.sh   # local frontend against cloud runtime (API Key)

# Outputs are written to .env.cloud (OBS, MOCK_TAX_URL, RDS_HOST, etc.)

# Clean up in reverse order: delete AgentArts Runtime versions/gateway target/gateway/VPC Ingress, then destroy Terraform resources (including NAT)
./scripts/destroy.sh
```

Terraform variables (`infra/terraform/variables.tf` / `terraform.tfvars.example`):

- `region` (default `cn-southwest-2`), `project_prefix` (default `sac-demo-einvoice`)
- `enable_rds` (default `true`), `rds_flavor`, `rds_storage_gb`, `rds_password`
- `ecs_flavor_id` (default `s6.medium.2`), `ecs_image_name` (default `Ubuntu 22.04 server 64bit`)
- `mock_tax_source_b64` (injected automatically by `deploy.sh`)

`deploy.sh` passes the Terraform VPC/subnet IDs to `scripts/setup_agentarts.py`, which creates the `aa-einvoice-ingress` AgentArts ingress (VPC inbound network with public access enabled for local debugging and VPC access) bound to that subnet. AgentArts Runtime can then resolve its private zone domain from inside the VPC. The calling identity needs `agentarts::createCoreIngress`, `agentarts::listCoreIngresses`, etc.

The Mock Tax ECS is exposed through Nginx + certbot as `https://<public-ip>` (ports 80/443), because AgentArts OpenAPI targets require a single static HTTPS `servers` URL. It uses Let's Encrypt short-lived IP address certificates (Certbot >= 5.4, renewed daily), so no domain name or ICP filing is required. `setup_agentarts.py` also down-converts FastAPI OpenAPI 3.1 output to 3.0.3 and gives every operation a short unique `operationId`.

### AgentArts Runtime deployment (SDK)

Terraform also creates the runtime outbound network path: EIP + NAT gateway + SNAT rule + default route (`0.0.0.0/0 -> NAT`), so an AgentArts Runtime in this VPC can reach ModelArts MaaS and the Mock Tax HTTPS endpoint.

The runtime is deployed separately with the AgentArts SDK CLI. `.agentarts_config.yaml` is intentionally gitignored because it contains secrets. Its key settings are:

- `platform: linux/arm64`, `arch: arm64`
- `invoke_config.port: 8080`, `url_match_type: PREFIX_MATCH`
- `network_config: VPC` (same VPC/subnet/security group as Terraform)
- `identity_configuration: API_KEY`
- environment variables from `.env` (`POSTGRES_*`, `OBS_*`, `VISION_MODEL_*`, `MOCK_TAX_URL=https://<EIP>`)

```bash
source .env
export HUAWEICLOUD_SDK_AK=...
export HUAWEICLOUD_SDK_SK=...
export DOCKER_DEFAULT_PLATFORM=linux/arm64
export BUILDKIT_USE_OCI_MEDIA_TYPES=0   # Docker 27+ with SWR basic
uv run agentarts launch --description "e-Invoice Compliance Pipeline runtime"
```

This builds/pushes the ARM64 image to SWR and creates/updates the `aa-einvoice-compliance` runtime. Use `agentarts invoke ... --bearer-token <API_KEY>` to test it.

> Important: if `runtime.artifact_source.url` is non-null, `agentarts launch` reuses that image and skips rebuilding. Set it to `null` when you need to rebuild after application code changes.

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
