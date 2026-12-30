#!/bin/bash
set -e

FASTAPI_P="${FASTAPI_PORT:-8123}"
CADDY_P="${PORT:-8080}"

mkdir -p /app/logs /app/storage

echo "[Entrypoint] Starting FastAPI on 127.0.0.1:${FASTAPI_P}..."
python main.py 2>&1 | tee -a /app/logs/agent.log &
AGENT_PID=$!

echo "[Entrypoint] Waiting for FastAPI /ping..."
READY=false
for _ in $(seq 1 90); do
  if ! kill -0 "$AGENT_PID" 2>/dev/null; then
    echo "[Entrypoint] FastAPI exited unexpectedly"
    tail -n 80 /app/logs/agent.log || true
    exit 1
  fi
  if python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${FASTAPI_P}/ping', timeout=2)" >/dev/null 2>&1; then
    READY=true
    break
  fi
  sleep 1
done

if [ "$READY" != true ]; then
  echo "[Entrypoint] FastAPI did not become ready"
  tail -n 80 /app/logs/agent.log || true
  exit 1
fi

echo "[Entrypoint] Starting Caddy on 0.0.0.0:${CADDY_P}..."
caddy run --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 | tee -a /app/logs/caddy.log &
CADDY_PID=$!

wait -n "$AGENT_PID" "$CADDY_PID"
echo "[Entrypoint] A service exited"
