#!/usr/bin/env bash
# One-time setup on a fresh Ubuntu 22.04/24.04 server (e.g. Oracle Cloud Always Free).
# Usage: sudo bash setup-server.sh yourname.duckdns.org
set -euo pipefail
HOST="${1:?give your hostname, e.g. yourname.duckdns.org}"
APP=/opt/gold-news-ai

apt-get update
apt-get install -y python3-venv python3-pip postgresql git nodejs npm debian-keyring debian-archive-keyring apt-transport-https curl
# Caddy (HTTPS reverse proxy)
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' > /etc/apt/sources.list.d/caddy-stable.list
apt-get update && apt-get install -y caddy

id gna >/dev/null 2>&1 || useradd --system --home "$APP" --shell /usr/sbin/nologin gna

# Database with a random password
DBPW=$(python3 -c "import secrets; print(secrets.token_urlsafe(24))")
sudo -u postgres psql -tc "SELECT 1 FROM pg_roles WHERE rolname='gna'" | grep -q 1 || \
  sudo -u postgres psql -c "CREATE ROLE gna LOGIN PASSWORD '$DBPW'"
sudo -u postgres psql -tc "SELECT 1 FROM pg_database WHERE datname='gna'" | grep -q 1 || \
  sudo -u postgres createdb -O gna gna

cd "$APP/newsapp/backend"
python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
# editable: the app reads gna/data and serves ../../admin/dist from the source tree
.venv/bin/pip install -q -e .
if [ ! -f .env ]; then
  cp .env.example .env
  sed -i "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+psycopg://gna:$DBPW@127.0.0.1:5432/gna|" .env
  sed -i "s|^JWT_SECRET=.*|JWT_SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')|" .env
  echo ">>> Edit $APP/newsapp/backend/.env: set ADMIN_EMAIL and ADMIN_PASSWORD, then re-run this script."
fi
chmod 600 .env
( cd "$APP/newsapp/admin" && npm ci --no-audit --no-fund && npm run build )
chown -R gna:gna "$APP"
sudo -u gna .venv/bin/alembic upgrade head
sudo -u gna .venv/bin/python -m gna.cli create-admin || true
sudo -u gna .venv/bin/python -m gna.cli sync-calendar

cp "$APP/newsapp/deploy/gold-news-ai.service" /etc/systemd/system/
sed "s/YOUR-NAME.duckdns.org/$HOST/" "$APP/newsapp/deploy/Caddyfile" > /etc/caddy/Caddyfile
systemctl daemon-reload
systemctl enable --now gold-news-ai
systemctl restart caddy
echo "Done. Admin dashboard: https://$HOST/admin   API for the app: https://$HOST"
