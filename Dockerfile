# syntax=docker/dockerfile:1
FROM python:3.13-slim

ENV DEBIAN_FRONTEND=noninteractive \
    PYTHONUNBUFFERED=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_DEFAULT_INDEX=https://repo.huaweicloud.com/repository/pypi/simple \
    PORT=8080 \
    FASTAPI_PORT=8123

# Runtime binaries: uv for Python dependency management, Caddy for the HTTP gateway.
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
COPY --from=caddy:2-alpine /usr/bin/caddy /usr/bin/caddy

WORKDIR /app

# Install Python dependencies from the locked environment.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --python /usr/local/bin/python

# Application code, sample invoices, and the prebuilt Vue frontend.
COPY app ./app
COPY main.py ./
COPY samples ./samples
COPY frontend/dist ./frontend/dist
COPY Caddyfile /etc/caddy/Caddyfile
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh \
    && mkdir -p /app/storage /app/logs

ENV PATH="/app/.venv/bin:${PATH}"

EXPOSE 8080
ENTRYPOINT ["/app/docker-entrypoint.sh"]
