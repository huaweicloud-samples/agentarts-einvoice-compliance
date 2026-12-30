# e-Invoice Compliance Pipeline Demo (AgentArts)

[English](README.md) | 简体中文

基于 **FastAPI + LangGraph 固定工作流 + 多模态大模型 OCR + Vue 3 合规工作台** 的电子发票合规流水线 Demo，面向马来西亚 MyInvois、新加坡 InvoiceNow / PINT-SG、越南 Hóa đơn điện tử 等 APAC 电子发票场景，集成华为云 **AgentArts**（MCP 网关）、**OBS**、**RDS PostgreSQL** 与 **ECS Mock 税局服务**。

## 核心特性

- **多模态大模型 OCR**：默认调用 ModelArts MaaS `deepseek-v4.1-flash`（OpenAI 兼容 Vision API），支持图片与 PDF（自动转 PNG），不使用本地 OCR；输出结构化字段、逐字段置信度及多发票拆分结果。
- **LangGraph 固定工作流（可中断 / 恢复）**：
  `upload_and_archive` → `multimodal_ocr` →（低置信度 `< 0.85`）`human_review` 人工确认 `interrupt()` → `validate_compliance` →（合规通过）`submit_to_tax` → `persist_audit`。工作流状态由 `AsyncPostgresSaver` 持久化。
- **Agent Runtime 确定性合规校验**：规则引擎为纯标准库实现，可直接在 Agent Runtime 中执行，无需代码解释器沙箱。
- **五条合规规则**：
  | 规则 | 名称 | 说明 |
  | --- | --- | --- |
  | R01 | Required Fields Completeness | 检查发票号、开票日期、供应商/买方、金额等必填字段完整性 |
  | R02 | Tax ID Format (MY/SG/VN) | 按国家校验 TIN / UEN / MST 与 GST/SST 注册号格式 |
  | R03 | Amount Reconciliation | 校验 `subtotal + tax_amount == total_amount`，输出差额与修复建议 |
  | R04 | Tax Rate Sanity Check | 校验有效税率是否落在 0%–25% 合理区间 |
  | R05 | Duplicate Invoice Detection | 与已提交发票号比对，拦截重复提交 |
- **非对话框合规工作台**：原图/PDF 预览、样例一键演示、流水线实时进度、OCR 置信度徽章、违规差额与修复建议、人工确认/字段编辑后重新校验、UIN 回执卡片与审计事件时间线。界面支持中英文切换（English / 简体中文），健康/状态按需加载（不持续轮询健康接口）。
- **审计与存储**：原件与合规报告 JSON 归档至本地 `storage/`，配置 OBS 后自动同步至私有 OBS 桶；全程记录 `AuditEvent` 审计轨迹。
- **按需云部署**：Terraform 默认 `region = "cn-southwest-2"`、`enable_rds = true`，按需创建 VPC/子网/安全组、私有 OBS 桶、ECS（cloud-init 部署 `mock-tax :8005`，并由 Nginx + certbot 提供 HTTPS）、RDS PostgreSQL，以及供 AgentArts Runtime 出网使用的 NAT 网关。脚本会注册 AgentArts MCP 网关/OpenAPI Target，并由 `deploy.sh` 通过 AgentArts SDK 一并构建、部署 Runtime；Runtime 经 VPC 内网访问 RDS（不创建 VPC 入网网关）。

## 架构与工作流

```mermaid
flowchart TB
    FE["Vue 3 合规工作台 (:5173)<br/>上传/样例 · 进度追踪 · 原件预览 · 人工复核 · 审计历史"]
    FE -->|"/api (Vite proxy)"| API

    subgraph API["FastAPI 后端 (:8123) — LangGraph StateGraph / AsyncPostgresSaver"]
        direction TB
        ROUTERS["Routers"] --> U["upload_and_archive"]
        U --> O["multimodal_ocr"]
        O -->|"置信度 &lt; 0.85"| H["human_review"]
        O -->|"置信度 &ge; 0.85"| V["validate_compliance<br/>(R01–R05, Agent Runtime)"]
        H --> V
        V -->|"passed_compliance = true"| T["submit_to_tax"]
        V -->|"passed_compliance = false"| P["persist_audit"]
        T --> P
        ROUTERS --> DB[("PostgreSQL（本地 / RDS）")]
        ROUTERS --> ST["StorageService<br/>本地 storage/ + 华为云 OBS"]
    end

    API -->|"Vision API"| MAAS["ModelArts MaaS"]
    API -->|"direct / AgentArts MCP Gateway"| TAX["Mock Tax Service (:8005)<br/>本地或 ECS"]
```

## 快速开始（本地启动）

前置条件：Python 3.13+、[uv](https://docs.astral.sh/uv/)、Node.js / npm、Docker（用于本地 PostgreSQL 容器；无 Docker 时可使用已有 PostgreSQL 或 `--no-pg`）。

```bash
# 1. 准备环境变量
cp .env.example .env
# 填写 VISION_MODEL_API_KEY、POSTGRES_*（及可选 OBS_* / AgentArts 配置）

# 2. 一键启动：本地 mock-tax (:8005) + 后端 (:8123) + 前端 (:5173)
#    首次会自动创建 PostgreSQL 容器并生成样例发票
./scripts/start.sh --local-tax
```

启动后访问：

- 工作台：http://localhost:5173
- 后端健康检查：http://localhost:8123/api/health
- Mock 税局：http://localhost:8005/health

`start.sh` 常用参数：

- `--local-tax`：同时启动本地 Mock Tax Service（端口 8005）。
- `--no-pg`：跳过本地 PostgreSQL 容器启动（连接外部/云上数据库时使用）。

单独启动后端：`uv run python main.py`。

## 样例与演示路径

`samples/` 提供 4 个演示样例（后 3 个可由 `samples/generate_samples.py` 合成）：

| sample_id          | 场景                                            | 预期结果                                     |
| ------------------ | ----------------------------------------------- | -------------------------------------------- |
| `example`          | 数据库示例发票（越南 CÔNG TY TNHH VẬN TẢI CIV） | OCR →（低置信度时）人工复核 → 合规校验       |
| `compliant`        | 合规发票：$1,000 + $60 = $1,060                 | 通过 → 提交税局 → 返回 UIN 回执              |
| `invalid_math_tax` | 缺 GST 号且金额不勾稽（差额 $190）              | 拦截（R02、R03）→ 展示差额与修复建议，不提交 |
| `blurry_low_conf`  | 模糊图片导致 OCR 置信度 < 0.85                  | 暂停 → 人工确认 → 恢复校验                   |

运行规则单元测试：

```bash
uv run pytest
```

## 环境变量

完整模板见 `.env.example`，主要配置项：

| 分类      | 变量                                                                     | 默认值 / 说明                                                           |
| --------- | ------------------------------------------------------------------------ | ----------------------------------------------------------------------- |
| 服务      | `FASTAPI_HOST` / `FASTAPI_PORT` / `API_PREFIX`                           | `0.0.0.0` / `8123` / `/api`                                             |
| 数据库    | `POSTGRES_HOST` / `PORT` / `DB` / `USER` / `PASSWORD`，或 `DATABASE_URL` | 本地默认 `127.0.0.1:5432/einvoice`                                      |
| 视觉模型  | `VISION_MODEL_NAME`                                                      | `deepseek-v4.1-flash`                                                   |
| 视觉模型  | `VISION_MODEL_BASE_URL`                                                  | `https://api.modelarts-maas.com/v2`                                     |
| 视觉模型  | `VISION_MODEL_API_KEY`                                                   | **必填**，模型调用密钥                                                  |
| 视觉模型  | `VISION_MODEL_MAX_TOKENS` / `OCR_CONFIDENCE_THRESHOLD`                   | `32768` / `0.85`                                                        |
| 存储      | `STORAGE_DIR`                                                            | `storage`（本地兜底目录）                                               |
| 存储      | `OBS_ENDPOINT` / `OBS_BUCKET` / `OBS_AK` / `OBS_SK`                      | 均配置后启用 OBS 同步                                                   |
| AgentArts | `AGENTARTS_REGION` / `AGENTARTS_GATEWAY_NAME` / `AGENTARTS_GATEWAY_URL` | `cn-southwest-2` / `aa-einvoice-gateway` / （空）                                                |
| Runtime   | `AGENTARTS_RUNTIME_BASE_URL` / `AGENTARTS_RUNTIME_NAME` / `AGENTARTS_RUNTIME_API_KEY` | AgentArts Runtime 访问网关 / `aa-einvoice-compliance` / 本地代理使用的 API Key                    |
| 税局      | `TAX_GATEWAY_MODE`                                                       | `direct`（直连 `MOCK_TAX_URL`）或 `gateway`（经 AgentArts MCP Gateway）；本地默认 `direct`，云端 Runtime 由 `deploy.sh` 注入为 `gateway` |
| 税局      | `MOCK_TAX_URL`                                                           | `http://127.0.0.1:8005`                                                 |
| IAM       | `HW_ACCESS_KEY` / `HW_SECRET_KEY` / `HW_REGION_NAME`                     | 与 Terraform provider 一致；同时兼容 `HUAWEICLOUD_SDK_AK` / `SK` / `REGION` |

## AK/SK 所需 IAM 权限

Terraform、`agentarts` CLI/SDK 和应用中的 OBS 客户端共用同一组 AK/SK。临时 Demo 账号可直接授予对应服务的 FullAccess/Administrator 权限；生产环境建议按下表按最小权限收敛。

| 模块 | 所需权限 / 示例 |
| --- | --- |
| VPC / EIP / NAT | `vpc:vpcs:*`、`vpc:subnets:*`、`vpc:securityGroups:*`、`vpc:securityGroupRules:*`、`vpc:routeTables:*`、`vpc:publicIps:*`、`vpc:bandwidths:*`、`nat:natGateways:*`、`nat:snatRules:*` |
| ECS / IMS / EVS | `ecs:servers:*`、`ecs:serverInterfaces:*`、`ecs:serverKeypairs:*`、`evs:volumes:*`、`ims:images:list` |
| RDS | `rds:instance:*`（创建/删除 PostgreSQL 实例及存储） |
| OBS | `obs:bucket:*`、`obs:object:*`（创建/删除桶，上传/读取/列举/删除对象） |
| SWR | `swr:namespace:*`、`swr:repo:*`、`swr:repo:upload`、`swr:repo:download`（创建仓库并推送/拉取 Runtime 镜像） |
| AgentArts | `agentarts:gateway:*`、`agentarts:runtime:*`（当前 IAM 系统策略目录中无此前缀，需以 AgentArts 实际发布的权限项为准）；Runtime 部署还需要 `AgentArtsCoreRunFullAccessPolicy` 和 SWR 写权限 |
| IAM | `iam:agencies:createV5`、`iam:agencies:pass`（AgentArts Runtime 执行委托） |

说明：

- `VISION_MODEL_API_KEY` 是 ModelArts MaaS 的模型调用密钥，和 IAM AK/SK 是两套凭据。
- AK/SK 需要能读取 Terraform state 中的资源，并调用 AgentArts 控制面与数据面接口。
- 各区域/控制台版本的实际 action 名称可能略有差异，生产使用前建议在 IAM 策略模拟器中验证。
- 快速 Demo 可给账号授予对应服务的 FullAccess 策略，并额外授予 `AgentArtsCoreRunFullAccessPolicy`。

## 云端部署与清理

前置条件：Terraform ≥ 1.5、已配置华为云凭证、初始化 `terraform -chdir=infra/terraform init`（`deploy.sh` 会自动执行）。

```bash
# 华为云凭证（也可使用 HW_ACCESS_KEY / HW_SECRET_KEY）
export HUAWEICLOUD_SDK_AK="your-ak"
export HUAWEICLOUD_SDK_SK="your-sk"
export HUAWEICLOUD_SDK_REGION="cn-southwest-2"

# 部署 VPC/OBS/ECS mock-tax/RDS + NAT，注册 AgentArts MCP Gateway Target，
# 并构建/推送镜像、创建 AgentArts Runtime（deploy.sh 末步自动执行）
./scripts/deploy.sh
./scripts/start_cloud_frontend.sh   # 本地前端连接云端 Runtime（API Key）

# 输出写入 .env.cloud（OBS、MOCK_TAX_URL、RDS_HOST 等）

# 逆序清理：先删除 AgentArts Runtime/网关/网关目标，再销毁 Terraform 资源（含 NAT），最后删除本地残留文件（.env.cloud、.agentarts_config.yaml、terraform state/logs）
./scripts/destroy.sh
```

`destroy.sh` 同时会删除部署在项目目录里留下的本地文件：`.env.cloud`、`.agentarts_config.yaml`（含密钥）、Terraform state 文件，以及 `logs/terraform-*`（init/plan/apply/destroy 日志与保存的 plan）。如需更彻底清理，可传 `CLEAN_LOGS=1`（整个 `logs/`）、`CLEAN_STORAGE=1`（本地 `storage/` 数据）、`CLEAN_FRONTEND_DIST=1`（`frontend/dist/`）。

Terraform 变量（`infra/terraform/variables.tf` / `terraform.tfvars.example`）：

- `region`（默认 `cn-southwest-2`）、`project_prefix`（默认 `sac-demo-einvoice`）
- `enable_rds`（默认 `true`）、`rds_flavor`、`rds_storage_gb`、`rds_password`
- `ecs_flavor_id`（默认 `s6.medium.2`）、`ecs_image_name`（默认 `Ubuntu 22.04 server 64bit`）
- `mock_tax_source_b64`（由 `deploy.sh` 自动注入）

`scripts/setup_agentarts.py` 只注册 AgentArts MCP 网关 / Mock Tax OpenAPI Target，**不再创建 AgentArts VPC 入网网关**。Runtime 通过自身的 `network_config`（与 RDS 同一 VPC/子网/安全组）加上 RDS 安全组放行 VPC 网段 tcp/5432 的规则（`infra/terraform/main.tf` 的 `allow_pg_vpc`），经 VPC 内网直连 RDS。VPC 入网网关只用于让 VPC 内其他服务访问 Runtime（入站方向），本 Demo 不需要。

Mock Tax ECS 通过 Nginx + certbot 暴露为 `https://<公网IP>`（开放 80/443 端口）。使用 Let's Encrypt 的短有效期 IP 地址证书（Certbot >= 5.4，每天自动续期），因此不需要域名和 ICP 备案。这是因为 AgentArts OpenAPI Target 要求 `servers` 只能是一个静态 HTTPS URL；`setup_agentarts.py` 同时会把 FastAPI 的 OpenAPI 3.1 输出降级为 3.0.3，并为每个 operation 生成简短唯一的 `operationId`。

### AgentArts Runtime 部署（SDK）

Terraform 同时创建 Runtime 的出网链路：EIP + NAT 网关 + SNAT 规则 + 默认路由（`0.0.0.0/0 -> NAT`），使 VPC 内的 AgentArts Runtime 可以访问 ModelArts MaaS 和 Mock Tax HTTPS 地址。

`./scripts/deploy.sh` 现在会把 Runtime 部署作为**最后一步自动完成**（无需再手动 `agentarts launch`）：

1. `scripts/gen_agentarts_config.py` 依据**当前** `terraform output` + `.env.cloud` + `.env` 重新生成 `.agentarts_config.yaml`（VPC/子网/安全组、RDS、OBS、Mock Tax 全部取最新，避免指向旧资源）。该文件含密钥（DB 密码、API Key），已加入 `.gitignore`。
2. `agentarts launch` 构建 Runtime 镜像、推送到 SWR，并创建/更新 `aa-einvoice-compliance` Runtime。

关键配置：

- `invoke_config.port: 8080`、`url_match_type: PREFIX_MATCH`
- `network_config: VPC`（与 Terraform 使用同一 VPC/子网/安全组）——这是 Runtime 走内网访问 RDS 的关键；`POSTGRES_HOST` = `terraform output rds_host`，`POSTGRES_DB` = `einvoice`（`deploy.sh` 会创建该库并归属 `root`，因为 RDS 默认 `postgres` 库属 `rdsAdmin`，PG15 下无法在其 `public` schema 建表），RDS 安全组放行 VPC 网段的 tcp/5432
- `identity_configuration: API_KEY`（key = `.env` 的 `AGENTARTS_RUNTIME_API_KEY`）
- 环境变量来自 `.env`（`POSTGRES_*`、`OBS_*`、`VISION_MODEL_*`、`MOCK_TAX_URL=https://<EIP>`），并自动注入 `TAX_GATEWAY_MODE=gateway`、`AGENTARTS_GATEWAY_URL`、`AGENTARTS_MCP_PROTOCOL_VERSION=2025-03-26`

Runtime 部署相关开关（传给 `deploy.sh` 的环境变量）：

- `DEPLOY_RUNTIME=0` —— 跳过 Runtime 部署（只建基础设施 + 网关）。
- `RUNTIME_ARCH=x86_64|arm64` —— 镜像目标架构，默认取构建机架构（原生编译，快、无需 QEMU）；后端两种都支持。
- `RUNTIME_SKIP_BUILD=1` —— 复用 `runtime.artifact_source.url` 已指向的镜像（需先设置），不重新构建。

手动等价命令（如需手工改配置）：

```bash
source .env
export HUAWEICLOUD_SDK_AK=... HUAWEICLOUD_SDK_SK=...
python scripts/gen_agentarts_config.py          # 依据当前基础设施重新生成配置
export DOCKER_DEFAULT_PLATFORM=linux/amd64      # 与 RUNTIME_ARCH 对应
export BUILDKIT_USE_OCI_MEDIA_TYPES=0           # Docker 27+ + SWR 基础版
uv run agentarts launch --agent aa-einvoice-compliance --description "e-Invoice Compliance Pipeline runtime"
```

可用 `agentarts invoke ... --bearer-token <API_KEY>` 验证，或 `curl -s $AGENTARTS_RUNTIME_BASE_URL/runtimes/aa-einvoice-compliance/invocations/api/health -H "Authorization: Bearer $AGENTARTS_RUNTIME_API_KEY"`。

> 注意：如果 `runtime.artifact_source.url` 非空，`agentarts launch` 会复用该镜像并跳过重新构建。`scripts/gen_agentarts_config.py` 每次写入 `null`，因此每次 `deploy.sh` 都会用当前源码重新构建。

> 部署了新的 Runtime **版本**后，记得重启一次 `./scripts/start_cloud_frontend.sh`，让本地代理用新会话绑定到新版本。旧代理会话可能仍停留在上一个 Runtime 版本（例如从 `direct` 切到 `gateway` 后仍显示旧行为），表现为 `channel` 异常（如仍是 `direct-http`）。

### 调用网关 Target（IAM 鉴权）

MCP 网关以 `authorizer_type=iam` 创建。`scripts/gen_agentarts_config.py` 会向 Runtime 注入 `TAX_GATEWAY_MODE=gateway`、自动发现的 `AGENTARTS_GATEWAY_URL`（网关 MCP 入口 `https://<gw>-defaultgw-…/mcp`）以及 `AGENTARTS_MCP_PROTOCOL_VERSION=2025-03-26`，所以报税默认就经网关 Target 提交（设 `CLOUD_TAX_GATEWAY_MODE=direct` 可回退直连）。凭证用 IAM `HW_ACCESS_KEY`/`HW_SECRET_KEY`（Runtime 内会回退用 `OBS_AK`/`OBS_SK`）。

`app/services/tax_client.py` 遵循 AgentArts 网关真实的 MCP 调用契约：

- 用 **V11-HMAC-SHA256** 签名（`agentarts.sdk.utils.signer_v11`），签名覆盖 `host` 与 `x-sdk-content-sha256: UNSIGNED-PAYLOAD` 头（旧的 V4 `SDK-HMAC-SHA256` 会被网关以 `401 Authentication failed` 拒绝）。
- `initialize` 握手（协议 `2025-03-26`）拿 `mcp-session-id` → `tools/list` 发现带 target 前缀的工具 `<gateway-target>_submitEinvoice` → `tools/call`，`arguments={"body": <payload>}`。
- 审计事件/回执的 `channel` 会记为 `agentarts-mcp-gateway`，据此可确认确实经过网关 Target。

## 云部署费用预估

| 资源                    | Terraform 默认配置 / 规格                                                          | 计费方式 | 按需价格                                                                          |
| ----------------------- | ---------------------------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------- |
| ECS（Mock Tax Service） | `s6.medium.2`（1 vCPU / 2 GB 内存，Linux，40 GB 系统盘）                            | 按需     | 0.02 美元/小时（含 40 GB 系统盘）                                                  |
| RDS PostgreSQL          | `rds.pg.n1.large.2`（2 vCPU / 4 GB 内存，单机，SSD 云盘）                          | 按需     | 0.049 美元/小时                                                                   |
| RDS 存储                | CLOUDSSD 40 GB（Terraform `rds_storage_gb` 默认值）；参考 EVS 通用型 SSD           | 按需     | 0.00013 美元/GB/小时（参考）                                                      |
| EIP 带宽                | 动态 BGP `5_bgp` 按流量计费（Terraform 带宽 5 Mbit/s，`charge_mode = "traffic"`）  | 按需     | 上行流量 0.123 美元/GB；下行 0 美元                                               |
| NAT 网关                | 小型（`spec = 1`），EIP 5 Mbit/s 按流量计费                                       | 按需     | 1.829 美元/天 + EIP 流量费                                                        |
| OBS                     | 私有桶，标准存储                                                                   | 按需     | 存储 0.0000206 美元/GB/月；PUT/GET 0.001 美元/万次请求；公网下载 0.038 美元/GB 起 |

说明：

- **不包含**：ModelArts MaaS `deepseek-v4.1-flash` 的 Token / 视觉推理费用、AgentArts 服务费用、上表以外产品的流量费用、快照与备份费用。
- ECS 参考价含 40 GB 系统盘；RDS 存储行按云硬盘价格作参考，实际以账单中的 RDS 存储单价为准。
- 短时 Demo 建议 `./scripts/deploy.sh` 部署后尽快 `./scripts/destroy.sh` 清理，避免持续计费。
- 如需跳过 RDS 并复用已有 PostgreSQL，可通过 Terraform 变量设置 `enable_rds = false`。
