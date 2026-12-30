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

OBS_BUCKET="${OBS_BUCKET:-}"
if [ -z "${OBS_BUCKET}" ]; then
  OBS_BUCKET="$(terraform -chdir="${TF_DIR}" output -raw obs_bucket_name 2>/dev/null || true)"
fi
if [ -z "${OBS_BUCKET}" ] && [ -f "${ROOT_DIR}/.env.cloud" ]; then
  OBS_BUCKET="$(grep '^OBS_BUCKET=' "${ROOT_DIR}/.env.cloud" 2>/dev/null | cut -d= -f2- || true)"
fi
OBS_ENDPOINT="${OBS_ENDPOINT:-https://obs.${REGION}.myhuaweicloud.com}"

echo "==> Step 1/3: Cleaning up AgentArts components in reverse dependency order (region=${REGION})..."
"${PYTHON_BIN}" - <<PY || true
import os
os.environ["HUAWEICLOUD_SDK_REGION"] = "${REGION}"
prefix = "aa-einvoice"
ak = os.getenv("HW_ACCESS_KEY") or os.getenv("HUAWEICLOUD_SDK_AK") or os.getenv("CLOUD_SDK_AK") or ""
sk = os.getenv("HW_SECRET_KEY") or os.getenv("HUAWEICLOUD_SDK_SK") or os.getenv("CLOUD_SDK_SK") or ""
if ak:
    os.environ["HUAWEICLOUD_SDK_AK"] = ak
if sk:
    os.environ["HUAWEICLOUD_SDK_SK"] = sk

try:
    from agentarts.sdk.gateway import GatewayClient
    gw = GatewayClient()
    for g in gw.list_gateways(limit=100).data.get("gateways", []):
        if g.get("name", "").startswith(prefix):
            gid = g.get("gateway_id") or g.get("id")
            for t in gw.list_gateway_targets(gateway_id=gid, limit=100).data.get("targets", []):
                tid = t.get("target_id") or t.get("id")
                gw.delete_gateway_target(gateway_id=gid, target_id=tid)
                print("Deleted Gateway Target:", t.get("name"))
            gw.delete_gateway(gid)
            print("Deleted Gateway:", g.get("name"))
except Exception as e:
    print("Gateway cleanup skipped:", e)

try:
    from agentarts.sdk.service.runtime_client import RuntimeClient
    from agentarts.sdk.utils.constant import get_control_plane_endpoint

    runtime_client = RuntimeClient(control_endpoint=get_control_plane_endpoint("${REGION}"))
    runtime_names = {"aa-einvoice-compliance"}
    try:
        for agent in runtime_client.get_agents(limit=100):
            name = str(agent.get("name") or "")
            if name.startswith(prefix):
                runtime_names.add(name)
    except Exception as e:
        print("Runtime list skipped:", e)
    for name in sorted(runtime_names):
        try:
            if runtime_client.find_agent_by_name(name):
                runtime_client.delete_agent_by_name(name)
                print("Deleted Runtime:", name)
        except Exception as e:
            print(f"Runtime delete skipped for {name}: {e}")
except Exception as e:
    print("Runtime cleanup skipped:", e)

if "${OBS_BUCKET}":
    try:
        from obs import DeleteObjectsRequest, Object as ObsObject, ObsClient
        from urllib.parse import urlparse
        endpoint = "${OBS_ENDPOINT}"
        bucket = "${OBS_BUCKET}"
        obs_client = ObsClient(access_key_id=ak, secret_access_key=sk, server=endpoint)

        deleted = 0
        marker = None
        while True:
            listed = obs_client.listObjects(bucketName=bucket, marker=marker, max_keys=1000)
            if listed.status >= 300:
                print(f"OBS bucket cleanup skipped ({listed.status}): {bucket}")
                break
            body = listed.body
            objects = list(body.contents or [])
            if objects:
                request = DeleteObjectsRequest(False, [ObsObject(key=obj.key) for obj in objects])
                result = obs_client.deleteObjects(bucketName=bucket, deleteObjectsRequest=request)
                if result.status >= 300:
                    print(f"OBS deleteObjects failed ({result.status})")
                    break
                deleted += len(objects)
            if not body.is_truncated:
                break
            marker = body.next_marker
        print(f"OBS bucket emptied: {bucket} ({deleted} objects)")
        obs_client.close()
    except Exception as e:
        print("OBS bucket cleanup skipped:", e)
PY

echo "==> Step 2/3: Destroying Terraform-managed Huawei Cloud resources..."
mkdir -p "${ROOT_DIR}/logs"
TF_DESTROY_LOG="${TF_DESTROY_LOG:-${ROOT_DIR}/logs/terraform-destroy.log}"
TF_DESTROY_PLAN_FILE="${TF_DESTROY_PLAN_FILE:-${ROOT_DIR}/logs/terraform-destroy.tfplan}"
echo "==> terraform plan -destroy (summary only; full plan log: ${TF_DESTROY_LOG}.plan)"
if ! terraform -chdir="${TF_DIR}" plan -destroy -input=false -no-color -compact-warnings \
  -out="${TF_DESTROY_PLAN_FILE}" -var="region=${REGION}" > "${TF_DESTROY_LOG}.plan" 2>&1; then
  echo "[ERROR] Terraform destroy plan failed. Last output:"
  tail -n 100 "${TF_DESTROY_LOG}.plan" >&2 || true
  exit 1
fi
grep -E '^(Plan:|No changes\.)' "${TF_DESTROY_LOG}.plan" | tail -n 10 || true

echo "==> terraform apply destroy-plan (live output; full log: ${TF_DESTROY_LOG})"
set +e
terraform -chdir="${TF_DIR}" apply -auto-approve -input=false -no-color "${TF_DESTROY_PLAN_FILE}" 2>&1 | tee "${TF_DESTROY_LOG}"
TF_DESTROY_STATUS=${PIPESTATUS[0]}
set -e
if [ "${TF_DESTROY_STATUS}" -ne 0 ]; then
  echo "[ERROR] Terraform destroy failed (exit ${TF_DESTROY_STATUS}). See ${TF_DESTROY_LOG}" >&2
  exit "${TF_DESTROY_STATUS}"
fi

echo "==> Step 3/3: Removing leftover local files generated by the deployment..."
removed=()

# Always-safe, reproducible deployment artifacts (regenerated on next deploy.sh/launch)
for f in \
  "${ROOT_DIR}/.env.cloud" \
  "${TF_DIR}/terraform.tfstate" \
  "${TF_DIR}/terraform.tfstate.backup"; do
  if [ -e "${f}" ]; then
    rm -f "${f}"
    removed+=("${f#${ROOT_DIR}/}")
  fi
done

# .agentarts_config.yaml is gitignored and contains secrets (AK/SK, API keys, DB password);
# remove it on cleanup to avoid leaving credentials behind.
if [ -e "${ROOT_DIR}/.agentarts_config.yaml" ]; then
  rm -f "${ROOT_DIR}/.agentarts_config.yaml"
  removed+=(".agentarts_config.yaml")
fi

# Terraform/deploy log artifacts (init/plan/apply/destroy logs and saved plans)
shopt -s nullglob
for f in "${ROOT_DIR}"/logs/terraform-*; do
  rm -rf "${f}"
  removed+=("${f#${ROOT_DIR}/}")
done
shopt -u nullglob

# Optional, potentially destructive cleanups — enable explicitly, per area
if [ "${CLEAN_LOGS:-0}" = "1" ] && [ -d "${ROOT_DIR}/logs" ]; then
  rm -rf "${ROOT_DIR}/logs"
  removed+=("logs/")
fi
if [ "${CLEAN_STORAGE:-0}" = "1" ] && [ -d "${ROOT_DIR}/storage" ]; then
  rm -rf "${ROOT_DIR}/storage"
  removed+=("storage/")
fi
if [ "${CLEAN_FRONTEND_DIST:-0}" = "1" ] && [ -d "${ROOT_DIR}/frontend/dist" ]; then
  rm -rf "${ROOT_DIR}/frontend/dist"
  removed+=("frontend/dist/")
fi

if [ "${#removed[@]}" -gt 0 ]; then
  echo "    Removed: ${removed[*]}"
else
  echo "    No leftover local files to remove."
fi

echo "==> Cleanup complete."
