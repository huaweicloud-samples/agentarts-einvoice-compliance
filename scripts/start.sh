#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOCAL_TAX=false
USE_DOCKER_PG=true

for arg in "$@"; do
  case "$arg" in
    --local-tax) LOCAL_TAX=true ;;
    --no-pg) USE_DOCKER_PG=false ;;
  esac
done

mkdir -p "${ROOT_DIR}/logs"

if [ ! -f "${ROOT_DIR}/.env" ]; then
  echo "[WARN] .env not found; copying from .env.example"
  cp "${ROOT_DIR}/.env.example" "${ROOT_DIR}/.env"
fi

# Load .env variables for local PostgreSQL container config
set -a
# shellcheck disable=SC1091
source "${ROOT_DIR}/.env"
set +a

POSTGRES_HOST="${POSTGRES_HOST:-127.0.0.1}"
POSTGRES_PORT="${POSTGRES_PORT:-5432}"
POSTGRES_DB="${POSTGRES_DB:-einvoice}"
POSTGRES_USER="${POSTGRES_USER:-einvoice}"
POSTGRES_PASSWORD="${POSTGRES_PASSWORD:-change_me_strong_password}"
PG_CONTAINER_NAME="${PG_CONTAINER_NAME:-einvoice-pg}"

if [ "${USE_DOCKER_PG}" = true ] && { [ "${POSTGRES_HOST}" = "127.0.0.1" ] || [ "${POSTGRES_HOST}" = "localhost" ]; }; then
  if command -v docker >/dev/null 2>&1; then
    if docker ps -a --format '{{.Names}}' | grep -qx "${PG_CONTAINER_NAME}"; then
      echo "==> Starting existing PostgreSQL container '${PG_CONTAINER_NAME}'..."
      docker start "${PG_CONTAINER_NAME}" >/dev/null
    else
      echo "==> Creating and starting PostgreSQL container '${PG_CONTAINER_NAME}' (port ${POSTGRES_PORT})..."
      docker run -d \
        --name "${PG_CONTAINER_NAME}" \
        -e POSTGRES_DB="${POSTGRES_DB}" \
        -e POSTGRES_USER="${POSTGRES_USER}" \
        -e POSTGRES_PASSWORD="${POSTGRES_PASSWORD}" \
        -p "${POSTGRES_PORT}:5432" \
        -v "${PG_CONTAINER_NAME}-data:/var/lib/postgresql/data" \
        postgres:16-alpine >/dev/null
    fi
    echo "==> Waiting for PostgreSQL to be ready..."
    for i in $(seq 1 30); do
      if docker exec "${PG_CONTAINER_NAME}" pg_isready -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" >/dev/null 2>&1; then
        echo "    PostgreSQL is ready."
        break
      fi
      sleep 1
    done
  else
    echo "[WARN] docker not found; skipping local PostgreSQL container startup."
  fi
fi

if [ ! -f "${ROOT_DIR}/samples/sample_compliant.png" ]; then
  echo "==> Generating synthetic demo invoice samples..."
  python3 "${ROOT_DIR}/samples/generate_samples.py" || uv run python "${ROOT_DIR}/samples/generate_samples.py"
fi

PIDS=()
cleanup() {
  echo ""
  echo "==> Shutting down services..."
  for pid in "${PIDS[@]:-}"; do
    kill "${pid}" 2>/dev/null || true
  done
}
trap cleanup EXIT INT TERM

LOG_FILES=()

if [ "${LOCAL_TAX}" = true ]; then
  echo "==> Starting local Mock Tax Service on 0.0.0.0:8005 ..."
  uv run uvicorn main:app --app-dir "${ROOT_DIR}/mock-tax" --host 0.0.0.0 --port 8005 \
    > "${ROOT_DIR}/logs/mock-tax.log" 2>&1 &
  PIDS+=($!)
  LOG_FILES+=("${ROOT_DIR}/logs/mock-tax.log")
fi

echo "==> Starting FastAPI Backend on 0.0.0.0:8123 ..."
uv run python "${ROOT_DIR}/main.py" > "${ROOT_DIR}/logs/backend.log" 2>&1 &
PIDS+=($!)
LOG_FILES+=("${ROOT_DIR}/logs/backend.log")

if [ ! -d "${ROOT_DIR}/frontend/node_modules" ]; then
  echo "==> Installing frontend dependencies..."
  npm --prefix "${ROOT_DIR}/frontend" install
fi

echo "==> Starting Vue 3 Compliance Workbench on 0.0.0.0:5173 ..."
npm --prefix "${ROOT_DIR}/frontend" run dev -- --host 0.0.0.0 > "${ROOT_DIR}/logs/frontend.log" 2>&1 &
PIDS+=($!)
LOG_FILES+=("${ROOT_DIR}/logs/frontend.log")

echo ""
echo "e-Invoice Compliance Pipeline is starting (bound to 0.0.0.0):"
echo "  Frontend: http://0.0.0.0:5173"
echo "  Backend:  http://0.0.0.0:8123/api/health"
if [ "${LOCAL_TAX}" = true ]; then
  echo "  Mock Tax: http://0.0.0.0:8005/health"
fi
echo "Streaming logs below. Press Ctrl+C to stop all services."
echo ""

sleep 1
tail -n 20 -f "${LOG_FILES[@]}" &
PIDS+=($!)

wait
