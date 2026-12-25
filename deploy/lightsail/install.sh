#!/bin/bash
# Run as root from the staged release on a dedicated Ubuntu 24.04 host.
set -euo pipefail
ip=${1:?public IPv4 address}
[[ "$ip" =~ ^[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+$ ]]
cd /opt/twiggy
tools=/opt/twiggy-tools/bin
for role in twiggy_owner twiggy; do
    id "$role" >/dev/null 2>&1 || useradd --system --no-create-home --shell /usr/sbin/nologin "$role"
    if ! sudo -u postgres psql -Atc "SELECT 1 FROM pg_roles WHERE rolname='$role'" | grep -qx 1; then
        sudo -u postgres createuser --no-createdb --no-createrole --no-superuser "$role"
    fi
done
if ! sudo -u postgres psql -Atc "SELECT 1 FROM pg_database WHERE datname='twiggy'" | grep -qx 1; then
    sudo -u postgres createdb -O twiggy_owner twiggy
fi
cd backend
UV_CONCURRENT_INSTALLS=1 UV_CONCURRENT_DOWNLOADS=2 "$tools/uv" sync --frozen --no-dev --no-build
owner() {
    sudo -u twiggy_owner env PYTHONDONTWRITEBYTECODE=1 DATABASE_URL='postgresql+asyncpg://twiggy_owner@/twiggy?host=/var/run/postgresql' .venv/bin/python -m "$@"
}
owner alembic upgrade head
owner scripts.seed data/official --dataset official
sudo -u twiggy_owner psql -d twiggy -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA public TO twiggy;
GRANT SELECT ON alembic_version,restaurants,dishes TO twiggy;
GRANT UPDATE(closed) ON restaurants TO twiggy;
GRANT UPDATE(available) ON dishes TO twiggy;
GRANT SELECT,INSERT ON users,order_items TO twiggy;
GRANT SELECT,INSERT,UPDATE ON profiles,chats,chat_turns,carts,order_previews,orders TO twiggy;
GRANT SELECT,INSERT,DELETE ON api_tokens,cart_items TO twiggy;
SQL
cd ..
install -m 644 deploy/lightsail/app.service /etc/systemd/system/twiggy.service
systemctl daemon-reload
systemctl enable twiggy.service
systemctl restart twiggy.service
curl --retry-connrefused --retry 6 --fail --silent --show-error http://127.0.0.1:8000/readyz
echo
if [[ ! -f /etc/letsencrypt/live/$ip/fullchain.pem ]]; then
    "$tools/certbot" certonly --non-interactive --agree-tos --register-unsafely-without-email --preferred-profile shortlived --webroot -w /var/www/html --ip-address "$ip"
fi
sed "s/PUBLIC_IP/$ip/g" deploy/lightsail/nginx.conf > /etc/nginx/sites-available/twiggy
ln -sfn /etc/nginx/sites-available/twiggy /etc/nginx/sites-enabled/default
nginx -t
systemctl reload nginx
printf '%s\n' '17 1,13 * * * root /opt/twiggy-tools/bin/certbot renew --quiet --deploy-hook "systemctl reload nginx"' > /etc/cron.d/twiggy-cert
systemctl enable --now cron
