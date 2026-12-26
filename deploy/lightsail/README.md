# Single-host deployment

The competition build uses an Ubuntu 24.04 Lightsail machine with 1 GB RAM and a public IPv4 address. One machine runs PostgreSQL, Uvicorn and nginx. No external storage, load balancer or hosted database is needed. The database shares the machine's failure domain. There is no separate replica or managed backup.

## Provision

1. Build the static export off-server with `npm ci` and `npm run build` in `web/`. Use the locked Python dependencies.
2. On a dedicated host install PostgreSQL, nginx, cron and python3-venv. In a virtual environment at `/opt/twiggy-tools` install uv 0.10.6 and Certbot 5.4 or newer. Allow HTTP and HTTPS. Temporarily restrict SSH to the administrator's network and verify the host key.
3. Stage `web/out`, `deploy/lightsail`, `backend/app`, `backend/scripts`, `backend/pyproject.toml`, `backend/uv.lock`, `backend/alembic`, `backend/alembic.ini` and the participant catalogue under `backend/data/official` in `/opt/twiggy`. Only the web export is served as static content. Exclude local environment files, caches, credentials and virtual environments.
4. Create `/etc/twiggy.env` as root with mode 0600. Set `PUBLIC_ORIGIN` to the exact HTTPS origin without a trailing slash. For approved model access also configure `GENIE_MODEL` and `GENIE_API_KEY` there. Keep the evaluation clock override unset. The service uses the local database socket and a separate runtime role.
5. Review [install.sh](install.sh) before using it. It configures this dedicated machine's default nginx site, migrates and seeds the database and registers with Let's Encrypt under its [subscriber agreement](https://letsencrypt.org/repository/). Run `sudo bash /opt/twiggy/deploy/lightsail/install.sh PUBLIC_IPV4` with the actual IP address. The cron job checks the short-lived certificate twice daily. Keep port 80 open for renewals. Verify with `sudo /opt/twiggy-tools/bin/certbot renew --dry-run --run-deploy-hooks --deploy-hook "systemctl reload nginx"`.
6. Check the homepage, `/healthz`, `/readyz` and the exact `/mcp` endpoint externally. With model access enabled, run `uv run python -m scripts.check_release --origin https://PUBLIC_IPV4 --live` from the local backend. This creates test accounts, two simulated orders and billable model calls. Close inbound SSH after maintenance.

## Operations

- Keep the Lightsail static IP `twiggy-genie-ip` attached to `twiggy-genie` in Mumbai. The public origin is `https://16.4.15.238`. A stop/start retains the attached address but interrupts service. [AWS billing](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-frequently-asked-questions-faq-billing-and-account-management.html) includes the attached static address. A detached address can incur fees. Release it when permanently retiring the host. Keep ports 80 and 443 available for certificate renewal and HTTPS. A service restart uses `sudo systemctl restart twiggy`. Check `systemctl status twiggy nginx postgresql cron` and HTTPS readiness after changes.
- Model reservations are stored in `/var/lib/twiggy/usage.db`. The [unit](app.service) allows 300 requests per IST day across users. It counts each provider request before sending and fails closed on storage errors. Direct MCP checkout does not require the provider.
- The public app uses simulated orders. Use fictional profiles. Before retiring the server, review retention needs and get approval for deletion. Stopping a Lightsail machine alone does not end charges.
