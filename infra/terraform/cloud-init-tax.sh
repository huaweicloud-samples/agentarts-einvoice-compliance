#!/usr/bin/env bash
set -euo pipefail

export DEBIAN_FRONTEND=noninteractive
apt-get update -y
apt-get install -y python3-pip python3-venv curl nginx

mkdir -p /opt/mock-tax
python3 -m venv /opt/mock-tax/.venv
/opt/mock-tax/.venv/bin/pip config set global.index-url https://repo.huaweicloud.com/repository/pypi/simple
/opt/mock-tax/.venv/bin/pip config set global.trusted-host repo.huaweicloud.com
/opt/mock-tax/.venv/bin/pip install --upgrade pip
/opt/mock-tax/.venv/bin/pip install fastapi uvicorn pydantic

if [ -n "${mock_tax_source_b64}" ]; then
  echo "${mock_tax_source_b64}" | base64 -d > /opt/mock-tax/main.py
fi

cat > /etc/systemd/system/mock-tax.service <<'SERVICE'
[Unit]
Description=Mock Tax Authority Service (:8005)
After=network.target

[Service]
Type=simple
WorkingDirectory=/opt/mock-tax
ExecStart=/opt/mock-tax/.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8005
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
SERVICE

systemctl daemon-reload
systemctl enable mock-tax
systemctl restart mock-tax

# Certbot >=5.4 supports short-lived IP address certificates. This avoids
# depending on a domain name or ICP filing while still giving HTTPS for the
# AgentArts OpenAPI target.
python3 -m venv /opt/certbot
/opt/certbot/bin/pip config set global.index-url https://repo.huaweicloud.com/repository/pypi/simple
/opt/certbot/bin/pip config set global.trusted-host repo.huaweicloud.com
/opt/certbot/bin/pip install --upgrade pip
/opt/certbot/bin/pip install "certbot>=5.4"

mkdir -p /var/www/html/.well-known/acme-challenge

cat > /etc/nginx/sites-available/mock-tax.conf <<'NGINX'
server {
    listen 80 default_server;
    server_name _;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        proxy_pass http://127.0.0.1:8005;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
NGINX

ln -sf /etc/nginx/sites-available/mock-tax.conf /etc/nginx/sites-enabled/mock-tax.conf
rm -f /etc/nginx/sites-enabled/default
nginx -t
systemctl enable nginx
systemctl restart nginx

for attempt in 1 2 3; do
  if /opt/certbot/bin/certbot certonly \
      --preferred-profile shortlived \
      --webroot --webroot-path /var/www/html \
      --ip-address ${mock_tax_public_ip} \
      --non-interactive --agree-tos --register-unsafely-without-email; then
    break
  fi
  sleep 15
done

CERT="/etc/letsencrypt/live/${mock_tax_public_ip}/fullchain.pem"

if [ -f "$${CERT}" ]; then
  cat > /etc/nginx/sites-available/mock-tax.conf <<'NGINX'
server {
    listen 80 default_server;
    server_name _;

    location ^~ /.well-known/acme-challenge/ {
        root /var/www/html;
    }

    location / {
        proxy_pass http://127.0.0.1:8005;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}

server {
    listen 443 ssl default_server;
    server_name _;

    ssl_certificate /etc/letsencrypt/live/${mock_tax_public_ip}/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/${mock_tax_public_ip}/privkey.pem;

    location / {
        proxy_pass http://127.0.0.1:8005;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
NGINX

  nginx -t
  systemctl reload nginx

  cat > /etc/cron.d/certbot-ip <<'CRON'
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
17 3 * * * root /opt/certbot/bin/certbot renew --quiet --deploy-hook "systemctl reload nginx"
CRON
  chmod 644 /etc/cron.d/certbot-ip
else
  echo "WARNING: Let's Encrypt IP certificate was not issued; HTTPS is not yet enabled." >&2
fi
