#!/usr/bin/env bash
set -u

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="${ROOT_DIR}/infra/terraform"
LOG_FILE="${TF_PLAN_LOG:-${TMPDIR:-/tmp}/terraform-plan-$(date +%Y%m%d-%H%M%S).log}"

terraform -chdir="${TF_DIR}" plan -input=false -no-color -compact-warnings "$@" >"${LOG_FILE}" 2>&1
STATUS=$?

if [ "${STATUS}" -eq 0 ]; then
  echo "Terraform plan succeeded."
  grep -E '^(No changes\.|Plan:)' "${LOG_FILE}" | tail -n 5 || true
else
  echo "Terraform plan failed (exit ${STATUS})." >&2
  # Show the useful tail (errors usually appear near the end).
  tail -n 60 "${LOG_FILE}" >&2 || true
fi

echo "Full plan log: ${LOG_FILE}"
exit "${STATUS}"
