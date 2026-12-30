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

echo "==> Provisioning AgentArts MCP Gateway and VPC Ingress..."
"${PYTHON_BIN}" "${ROOT_DIR}/scripts/setup_agentarts.py" \
  --region "${REGION}" \
  --mock-tax-url "${MOCK_TAX_URL}" \
  --vpc-id "${VPC_ID}" \
  --subnet-id "${SUBNET_ID}" || true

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
AGENTARTS_INGRESS_NAME=${AGENTARTS_INGRESS_NAME:-aa-einvoice-ingress}
EOF

echo "==> Cloud deployment complete. Outputs written to .env.cloud"
cat "${ROOT_DIR}/.env.cloud"
echo ""
echo "==> Start the cloud-connected local frontend with: ./scripts/start_cloud_frontend.sh"
echo "    Frontend: http://localhost:5173"
