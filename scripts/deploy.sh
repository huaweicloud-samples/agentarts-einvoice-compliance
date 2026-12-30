#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/infra/terraform"
PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "${PYTHON_BIN}" ]; then
  if [ -x "${ROOT_DIR}/.venv/bin/python" ]; then
    PYTHON_BIN="${ROOT_DIR}/.venv/bin/python"
  else
    PYTHON_BIN="$(command -v python3)"
  fi
fi
REGION="${HW_REGION_NAME:-${HUAWEICLOUD_SDK_REGION:-${AGENTARTS_REGION:-cn-southwest-2}}}"

echo "==> Encoding mock-tax/main.py for ECS cloud-init..."
MOCK_TAX_B64="$(base64 -w0 "${ROOT_DIR}/mock-tax/main.py")"

echo "==> Deploying pay-per-use Huawei Cloud infrastructure via Terraform (region=${REGION})..."
mkdir -p "${ROOT_DIR}/logs"
TF_APPLY_LOG="${TF_APPLY_LOG:-${ROOT_DIR}/logs/terraform-apply.log}"

echo "==> terraform init (log: ${TF_APPLY_LOG}.init)"
if ! terraform -chdir="${TF_DIR}" init -input=false -no-color -compact-warnings > "${TF_APPLY_LOG}.init" 2>&1; then
  echo "[ERROR] Terraform init failed:"
  tail -n 60 "${TF_APPLY_LOG}.init" >&2 || true
  exit 1
fi

TF_PLAN_FILE="${TF_PLAN_FILE:-${ROOT_DIR}/logs/terraform.tfplan}"
echo "==> terraform plan (summary only; full plan log: ${TF_APPLY_LOG}.plan)"
if ! terraform -chdir="${TF_DIR}" plan -input=false -no-color -compact-warnings \
  -out="${TF_PLAN_FILE}" \
  -var="region=${REGION}" \
  -var="mock_tax_source_b64=${MOCK_TAX_B64}" > "${TF_APPLY_LOG}.plan" 2>&1; then
  echo "[ERROR] Terraform plan failed. Last output:"
  tail -n 100 "${TF_APPLY_LOG}.plan" >&2 || true
  exit 1
fi
grep -E '^(Plan:|No changes\.)' "${TF_APPLY_LOG}.plan" | tail -n 10 || true

echo "==> terraform apply (live output; full log: ${TF_APPLY_LOG})"
set +e
terraform -chdir="${TF_DIR}" apply -auto-approve -input=false -no-color "${TF_PLAN_FILE}" 2>&1 | tee "${TF_APPLY_LOG}"
TF_APPLY_STATUS=${PIPESTATUS[0]}
set -e
if [ "${TF_APPLY_STATUS}" -ne 0 ]; then
  echo "[ERROR] Terraform apply failed (exit ${TF_APPLY_STATUS}). See ${TF_APPLY_LOG}" >&2
  exit "${TF_APPLY_STATUS}"
fi

MOCK_TAX_URL="$(terraform -chdir="${TF_DIR}" output -raw mock_tax_public_url)"
OBS_BUCKET="$(terraform -chdir="${TF_DIR}" output -raw obs_bucket_name)"
OBS_ENDPOINT="$(terraform -chdir="${TF_DIR}" output -raw obs_endpoint)"
RDS_HOST="$(terraform -chdir="${TF_DIR}" output -raw rds_host)"
VPC_ID="$(terraform -chdir="${TF_DIR}" output -raw vpc_id)"
SUBNET_ID="$(terraform -chdir="${TF_DIR}" output -raw subnet_id)"
NAT_GATEWAY_ID="$(terraform -chdir="${TF_DIR}" output -raw nat_gateway_id)"
NAT_PUBLIC_IP="$(terraform -chdir="${TF_DIR}" output -raw nat_public_ip)"
RDS_INSTANCE_ID="$(terraform -chdir="${TF_DIR}" output -raw rds_instance_id 2>/dev/null || true)"

echo "==> Waiting for Mock Tax Service at ${MOCK_TAX_URL}/health ..."
MOCK_TAX_READY=false
for i in $(seq 1 180); do
  if curl -fsS "${MOCK_TAX_URL}/health" >/dev/null 2>&1; then
    echo "    Mock Tax Service is healthy."
    MOCK_TAX_READY=true
    break
  fi
  if [ $((i % 12)) -eq 0 ]; then
    echo "    Still waiting for Mock Tax HTTPS (${i} x 5s). certbot/cloud-init may still be running..."
  fi
  sleep 5
done
if [ "${MOCK_TAX_READY}" != true ]; then
  echo "[WARN] Mock Tax Service is not healthy yet; check cloud-init/certbot on the ECS."
fi

echo "==> Provisioning AgentArts MCP Gateway (no VPC Ingress; runtime reaches RDS over intranet)..."
"${PYTHON_BIN}" "${ROOT_DIR}/scripts/setup_agentarts.py" \
  --region "${REGION}" \
  --mock-tax-url "${MOCK_TAX_URL}" || true

cat > "${ROOT_DIR}/.env.cloud" <<EOF
AGENTARTS_REGION=${REGION}
HW_REGION_NAME=${REGION}
HUAWEICLOUD_SDK_REGION=${REGION}
OBS_BUCKET=${OBS_BUCKET}
OBS_ENDPOINT=${OBS_ENDPOINT}
MOCK_TAX_URL=${MOCK_TAX_URL}
POSTGRES_HOST=${RDS_HOST}
POSTGRES_PORT=5432
VPC_ID=${VPC_ID}
SUBNET_ID=${SUBNET_ID}
NAT_GATEWAY_ID=${NAT_GATEWAY_ID}
NAT_PUBLIC_IP=${NAT_PUBLIC_IP}
EOF

echo "==> Infrastructure deployed. Outputs written to .env.cloud:"
cat "${ROOT_DIR}/.env.cloud"
echo ""

# ---------------------------------------------------------------------------
# Deploy the AgentArts Runtime (build ARM64 image -> SWR -> create runtime).
# deploy.sh used to stop at infra + MCP gateway; without this step the
# `aa-einvoice-compliance` runtime does not exist, so the cloud frontend's
# /api/* calls return 404 and everything is rendered as "local" with no samples.
# Set DEPLOY_RUNTIME=0 to skip, or RUNTIME_SKIP_BUILD=1 to reuse an existing image.
# ---------------------------------------------------------------------------
DEPLOY_RUNTIME="${DEPLOY_RUNTIME:-1}"
if [ "${DEPLOY_RUNTIME}" = "1" ]; then
  # AgentArts SDK reads HUAWEICLOUD_SDK_AK/SK; normalize from Terraform/SDK aliases.
  export HUAWEICLOUD_SDK_AK="${HUAWEICLOUD_SDK_AK:-${HW_ACCESS_KEY:-${CLOUD_SDK_AK:-}}}"
  export HUAWEICLOUD_SDK_SK="${HUAWEICLOUD_SDK_SK:-${HW_SECRET_KEY:-${CLOUD_SDK_SK:-}}}"
  export HUAWEICLOUD_SDK_REGION="${HUAWEICLOUD_SDK_REGION:-${REGION}}"

  # The app needs a database it owns. The RDS-default "postgres" DB is owned by
  # rdsAdmin, so a PostgreSQL 15 user cannot create tables in its public schema
  # ("permission denied for schema public"). Create a dedicated DB owned by root.
  CLOUD_POSTGRES_DB="${CLOUD_POSTGRES_DB:-einvoice}"
  if [ -n "${RDS_INSTANCE_ID}" ] && [ "${enable_rds:-true}" != "false" ]; then
    echo "==> Ensuring RDS database '${CLOUD_POSTGRES_DB}' exists..."
    "${PYTHON_BIN}" - "${RDS_INSTANCE_ID}" "${CLOUD_POSTGRES_DB}" "${REGION}" <<'PY' || true
import json, os, shutil, subprocess, sys
inst, db, region = sys.argv[1], sys.argv[2], sys.argv[3]
if not shutil.which("hcloud"):
    print(f"[db] hcloud CLI not found; create '{db}' manually if the runtime reports "
          f"'permission denied for schema public'.", file=sys.stderr)
    sys.exit(0)
_globals = [f"--cli-region={region}"]
_ak = os.getenv("HUAWEICLOUD_SDK_AK") or os.getenv("HW_ACCESS_KEY")
_sk = os.getenv("HUAWEICLOUD_SDK_SK") or os.getenv("HW_SECRET_KEY")
if _ak and _sk:
    _globals += [f"--cli-access-key={_ak}", f"--cli-secret-key={_sk}"]
    _tok = os.getenv("HUAWEICLOUD_SDK_SECURITY_TOKEN") or os.getenv("HW_SECURITY_TOKEN")
    if _tok:
        _globals.append(f"--cli-security-token={_tok}")
def run(*a):
    return subprocess.run(["hcloud", *a, *_globals], capture_output=True, text=True)
try:
    r = run("rds", "ListDatabases", f"--instance_id={inst}", "--limit=100", "--page=1")
    names = {d.get("name") for d in json.loads(r.stdout).get("databases", [])}
except Exception as exc:  # noqa: BLE001
    print(f"[db] could not list databases: {exc}", file=sys.stderr)
    names = set()
if db in names:
    print(f"[db] database '{db}' already exists")
    sys.exit(0)
c = run("rds", "CreateDatabase", f"--instance_id={inst}", f"--name={db}", "--character_set=UTF8")
out = (c.stdout or "") + (c.stderr or "")
if "successful" in out.lower() or '"resp"' in out:
    print(f"[db] created database '{db}' (owner=root)")
else:
    print(f"[db] WARN create '{db}' may have failed: {out.strip()}", file=sys.stderr)
PY
  fi

  echo "==> Generating .agentarts_config.yaml from the current deployment..."
  "${PYTHON_BIN}" "${ROOT_DIR}/scripts/gen_agentarts_config.py" --region "${REGION}"

  # Build image for the runtime arch. Default to the build host arch (native, fast);
  # override with RUNTIME_ARCH=arm64 to cross-build for the AgentArts ARM backend.
  if [ -z "${RUNTIME_ARCH:-}" ]; then
    case "$(uname -m)" in
      aarch64|arm64) RUNTIME_ARCH=arm64 ;;
      *) RUNTIME_ARCH=x86_64 ;;
    esac
  fi
  export RUNTIME_ARCH
  if [ -z "${DOCKER_DEFAULT_PLATFORM:-}" ]; then
    if [ "${RUNTIME_ARCH}" = "arm64" ]; then
      DOCKER_DEFAULT_PLATFORM=linux/arm64
    else
      DOCKER_DEFAULT_PLATFORM=linux/amd64
    fi
  fi
  export DOCKER_DEFAULT_PLATFORM
  export BUILDKIT_USE_OCI_MEDIA_TYPES="${BUILDKIT_USE_OCI_MEDIA_TYPES:-0}"

  AGENTARTS_BIN="${ROOT_DIR}/.venv/bin/agentarts"
  if [ ! -x "${AGENTARTS_BIN}" ]; then
    AGENTARTS_BIN="$(command -v agentarts || true)"
  fi
  if [ -z "${AGENTARTS_BIN}" ]; then
    echo "[WARN] agentarts CLI not found; skipping runtime deployment." >&2
  elif [ -z "${HUAWEICLOUD_SDK_AK}" ] || [ -z "${HUAWEICLOUD_SDK_SK}" ]; then
    echo "[WARN] HUAWEICLOUD_SDK_AK/SK not set; skipping runtime deployment." >&2
  else
    LAUNCH_ARGS=(launch --agent aa-einvoice-compliance --description "e-Invoice Compliance Pipeline runtime")
    if [ "${RUNTIME_SKIP_BUILD:-0}" = "1" ]; then
      LAUNCH_ARGS+=(--skip-build)
    fi
    echo "==> Deploying AgentArts Runtime 'aa-einvoice-compliance'..."
    echo "    (ARM64 image build + SWR push + runtime create/update; can take 10-20 min)"
    if ! ( cd "${ROOT_DIR}" && "${AGENTARTS_BIN}" "${LAUNCH_ARGS[@]}" ); then
      echo "[WARN] AgentArts runtime deployment failed; the cloud frontend will report 'local'" >&2
      echo "[WARN] until the runtime exists. Re-run: source .env && ${AGENTARTS_BIN} launch --agent aa-einvoice-compliance" >&2
    fi
  fi
fi
echo ""
echo "==> Runtime <-> RDS (intranet): the AgentArts runtime runs in the SAME VPC/subnet as RDS"
echo "    (vpc_id=${VPC_ID}, subnet_id=${SUBNET_ID}, POSTGRES_HOST=${RDS_HOST}); the RDS security-group"
echo "    rule allowing tcp/5432 from the VPC CIDR is provisioned by Terraform (see infra/terraform/main.tf)."
echo "    No AgentArts VPC Ingress is created; that is only needed for inbound access to the runtime."
echo ""
echo "==> Start the cloud-connected local frontend with: ./scripts/start_cloud_frontend.sh"
echo "    Frontend: http://localhost:5173"
echo ""
echo "==> Verify the runtime is live:"
echo "    curl -s \${AGENTARTS_RUNTIME_BASE_URL%/}/runtimes/aa-einvoice-compliance/invocations/api/health \\"
echo "      -H \"Authorization: Bearer \$AGENTARTS_RUNTIME_API_KEY\""
