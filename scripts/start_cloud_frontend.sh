#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "${ROOT_DIR}"

if [ -f .env ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

if [ -z "${AGENTARTS_RUNTIME_API_KEY:-}" ]; then
  echo "[ERROR] AGENTARTS_RUNTIME_API_KEY is not set in .env"
  exit 1
fi

RUNTIME_PROXY_PORT="${RUNTIME_PROXY_PORT:-8099}"
mkdir -p logs
node scripts/runtime_proxy.mjs > logs/runtime-proxy.log 2>&1 &
PROXY_PID=$!
trap 'kill ${PROXY_PID} 2>/dev/null || true' EXIT INT TERM

if [ ! -d frontend/node_modules ]; then
  echo "==> Installing frontend dependencies..."
  npm --prefix frontend install
fi

echo "==> Runtime proxy: http://127.0.0.1:${RUNTIME_PROXY_PORT} (log: logs/runtime-proxy.log)"
echo "==> Starting Vite frontend on http://localhost:5173 ..."
VITE_API_PROXY_TARGET="http://127.0.0.1:${RUNTIME_PROXY_PORT}" npm --prefix frontend run dev -- --host 0.0.0.0
