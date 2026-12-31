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
FASTAPI_PORT="${FASTAPI_PORT:-8123}"
API_PREFIX="${API_PREFIX:-/api}"

if [ "${USE_DOCKER_PG}" = true ] && { [ "${POSTGRES_HOST}" = "127.0.0.1" ] || [ "${POSTGRES_HOST}" = "localhost" ]; }; then
  if command -v docker >/dev/null 2>&1; then
    # --- Robust local PostgreSQL bootstrap -------------------------------
    # Guarantee the backend can actually reach PostgreSQL on
    # ${POSTGRES_HOST}:${POSTGRES_PORT}. Handles:
    #   * container stopped / crashed
    #   * container "running" but network broken (host port not reachable)
    #   * host port already taken by the sibling project's DB container
    pg_host_port_open() {
      (exec 3<>"/dev/tcp/${POSTGRES_HOST}/${POSTGRES_PORT}") >/dev/null 2>&1
    }
    pg_container_ready() {
      # The container must be genuinely reachable from the host -- not merely
      # "Up" in a broken network-less state, and not a sibling container owning
      # the port. Verify: running, has a network, actually publishes the port,
      # accepts connections internally, and the host port answers.
      [ "$(docker inspect -f '{{.State.Running}}' "${PG_CONTAINER_NAME}" 2>/dev/null || echo false)" = "true" ] || return 1
      docker inspect -f '{{json .NetworkSettings.Networks}}' "${PG_CONTAINER_NAME}" 2>/dev/null | grep -q '[^{}]' || return 1
      docker inspect -f '{{json .NetworkSettings.Ports}}' "${PG_CONTAINER_NAME}" 2>/dev/null | grep -q "${POSTGRES_PORT}" || return 1
      docker exec "${PG_CONTAINER_NAME}" pg_isready -U "${POSTGRES_USER}" -d "${POSTGRES_DB}" >/dev/null 2>&1 || return 1
      pg_host_port_open || return 1
    }
    wait_for_pg() {
      for _ in $(seq 1 30); do
        if pg_container_ready; then return 0; fi
        sleep 1
      done
      return 1
    }
    pg_port_owner() {
      docker ps --format '{{.Names}}\t{{.Ports}}' 2>/dev/null \
        | awk -v pat=":${POSTGRES_PORT}->" 'index($0, pat) { print $1; exit }'
    }
    free_pg_port() {
      local owner
      owner="$(pg_port_owner || true)"
      if [ -z "${owner}" ]; then return 0; fi
      if [ "${owner}" = "${PG_CONTAINER_NAME}" ]; then return 0; fi
      if [ "${owner#*-pg}" != "${owner}" ]; then
        echo "==> Port ${POSTGRES_PORT} is held by sibling DB container '${owner}'; stopping it (projects run one at a time locally)..."
        docker stop "${owner}" >/dev/null 2>&1 || true
      else
        echo "[ERROR] Port ${POSTGRES_PORT} is held by container '${owner}', which is not a project DB container."
        echo "        Stop it first: docker stop ${owner}"
        exit 1
      fi
    }
    run_pg_container() {
      docker rm -f "${PG_CONTAINER_NAME}" >/dev/null 2>&1 || true
      free_pg_port
      echo "==> Creating PostgreSQL container '${PG_CONTAINER_NAME}' (port ${POSTGRES_PORT})..."
      if ! docker run -d \
        --name "${PG_CONTAINER_NAME}" \
        -e POSTGRES_DB="${POSTGRES_DB}" \
        -e POSTGRES_USER="${POSTGRES_USER}" \
        -e POSTGRES_PASSWORD="${POSTGRES_PASSWORD}" \
        -p "${POSTGRES_PORT}:5432" \
        -v "${PG_CONTAINER_NAME}-data:/var/lib/postgresql/data" \
        postgres:16-alpine >/dev/null; then
        echo "[ERROR] Failed to start PostgreSQL container '${PG_CONTAINER_NAME}'."
        exit 1
      fi
      wait_for_pg || { echo "[ERROR] PostgreSQL did not become reachable on ${POSTGRES_HOST}:${POSTGRES_PORT}."; exit 1; }
    }

    # Free the host port first so we never start our own container into the
    # "Up but network-less" broken state caused by a port collision with the
    # other project's DB container.
    free_pg_port

    if docker ps -a --format '{{.Names}}' | grep -qx "${PG_CONTAINER_NAME}"; then
      echo "==> Starting existing PostgreSQL container '${PG_CONTAINER_NAME}'..."
      docker start "${PG_CONTAINER_NAME}" >/dev/null 2>&1 || true
      if ! wait_for_pg; then
        echo "[WARN] PostgreSQL container '${PG_CONTAINER_NAME}' is not reachable on ${POSTGRES_HOST}:${POSTGRES_PORT}; recreating it (data volume is preserved)..."
        run_pg_container
      fi
    else
      run_pg_container
    fi
    echo "    PostgreSQL is ready."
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

echo "==> Starting FastAPI Backend on 0.0.0.0:${FASTAPI_PORT} ..."
uv run python "${ROOT_DIR}/main.py" > "${ROOT_DIR}/logs/backend.log" 2>&1 &
BACKEND_PID=$!
PIDS+=(${BACKEND_PID})
LOG_FILES+=("${ROOT_DIR}/logs/backend.log")

# --- Start the frontend only AFTER the backend is actually healthy -----------
BACKEND_HEALTH_URL="http://127.0.0.1:${FASTAPI_PORT}${API_PREFIX}/health"
wait_for_backend() {
  for _ in $(seq 1 60); do
    if command -v curl >/dev/null 2>&1; then
      if curl -fsS -m 2 "${BACKEND_HEALTH_URL}" >/dev/null 2>&1; then return 0; fi
    elif (exec 3<>"/dev/tcp/127.0.0.1/${FASTAPI_PORT}") >/dev/null 2>&1; then
      return 0
    fi
    if ! kill -0 "${BACKEND_PID}" 2>/dev/null; then
      echo "[WARN] Backend process exited before becoming healthy. See logs/backend.log."
      return 1
    fi
    sleep 1
  done
  return 1
}
echo "==> Waiting for backend to become healthy at ${BACKEND_HEALTH_URL} ..."
if wait_for_backend; then
  echo "    Backend is ready."
else
  echo "[WARN] Backend did not become healthy in time; see logs/backend.log. Starting frontend anyway."
fi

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
echo "  Backend:  http://0.0.0.0:${FASTAPI_PORT}${API_PREFIX}/health"
if [ "${LOCAL_TAX}" = true ]; then
  echo "  Mock Tax: http://0.0.0.0:8005/health"
fi
echo "Streaming logs below. Press Ctrl+C to stop all services."
echo ""

sleep 1
tail -n 20 -f "${LOG_FILES[@]}" &
PIDS+=($!)

wait
