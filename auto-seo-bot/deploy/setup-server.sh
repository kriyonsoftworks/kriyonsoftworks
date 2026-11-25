#!/usr/bin/env bash
# Sets up Kriyon Auto SEO Bot on a fresh Ubuntu server (e.g. Oracle Cloud Always Free).
#
#   cd ~/auto-seo-bot
#   bash deploy/setup-server.sh seo.kriyonsoftworks.com
#
# Installs: Python packages, Claude Code, Caddy (automatic HTTPS), a service that
# keeps the dashboard running, and a weekly Autopilot timer (Mondays 07:00 server time).
# Safe to run again: it only adds what's missing.
set -euo pipefail

DOMAIN="${1:-}"
if [[ -z "$DOMAIN" ]]; then
  echo "Usage: bash deploy/setup-server.sh <domain>   e.g. seo.kriyonsoftworks.com" >&2
  exit 1
fi
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
RUN_USER="$(id -un)"
RUN_HOME="$HOME"
if [[ "$RUN_USER" == "root" ]]; then
  echo "Run this as your normal user (e.g. 'ubuntu'), not root. It uses sudo where needed." >&2
  exit 1
fi
cd "$APP_DIR"
echo "==> Installing in $APP_DIR for user $RUN_USER, domain $DOMAIN"

echo "==> System packages"
sudo apt-get update -qq
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq python3 python3-venv python3-pip curl caddy iptables-persistent

echo "==> Opening web ports 80 and 443 in the server firewall"
# Oracle's Ubuntu images reject everything except SSH by default. Insert ACCEPT rules
# before the first REJECT rule (if they aren't there yet) and make them permanent.
for port in 80 443; do
  if ! sudo iptables -C INPUT -p tcp --dport "$port" -m state --state NEW -j ACCEPT 2>/dev/null; then
    pos=$(sudo iptables -L INPUT --line-numbers -n | awk '$2=="REJECT"{print $1; exit}')
    if [[ -n "$pos" ]]; then
      sudo iptables -I INPUT "$pos" -p tcp --dport "$port" -m state --state NEW -j ACCEPT
    else
      sudo iptables -A INPUT -p tcp --dport "$port" -m state --state NEW -j ACCEPT
    fi
  fi
done
sudo netfilter-persistent save >/dev/null

echo "==> Python environment"
[[ -d .venv ]] || python3 -m venv .venv
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

echo "==> Claude Code"
if [[ ! -x "$RUN_HOME/.local/bin/claude" ]] && ! command -v claude >/dev/null; then
  curl -fsSL https://claude.ai/install.sh | bash
fi
CLAUDE_BIN="$(command -v claude || echo "$RUN_HOME/.local/bin/claude")"

echo "==> Settings file (.env)"
[[ -f .env ]] || cp .env.example .env
set_env() {  # set_env KEY VALUE  -> replace or append KEY=VALUE in .env
  if grep -q "^$1=" .env; then
    python3 - "$1" "$2" <<'PY'
import sys, re
key, value = sys.argv[1], sys.argv[2]
text = open(".env").read()
text = re.sub(rf"^{re.escape(key)}=.*$", f"{key}={value}", text, flags=re.M)
open(".env", "w").write(text)
PY
  else
    echo "$1=$2" >> .env
  fi
}
get_env() { grep -E "^$1=" .env | head -1 | cut -d= -f2- || true; }

set_env SEO_BOT_CLAUDE_BIN "$CLAUDE_BIN"
set_env BOT_PUBLIC_URL "https://$DOMAIN"
set_env SEO_BOT_DB "$APP_DIR/seo_bot.db"
NEW_PASSWORD=""
if [[ -z "$(get_env SEO_BOT_PASSWORD)" ]]; then
  NEW_PASSWORD="$(python3 -c 'import secrets; print(secrets.token_urlsafe(18))')"
  set_env SEO_BOT_USER admin
  set_env SEO_BOT_PASSWORD "$NEW_PASSWORD"
fi
chmod 600 .env  # keys and tokens: readable by this user only

echo "==> Services"
sudo tee /etc/systemd/system/seo-bot-web.service >/dev/null <<EOF
[Unit]
Description=Kriyon Auto SEO Bot dashboard
After=network-online.target

[Service]
User=$RUN_USER
WorkingDirectory=$APP_DIR
Environment=HOME=$RUN_HOME
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/seo-autopilot.service >/dev/null <<EOF
[Unit]
Description=Kriyon SEO autopilot

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$APP_DIR
Environment=HOME=$RUN_HOME
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python -m app.cli autopilot
EOF

sudo tee /etc/systemd/system/seo-autopilot.timer >/dev/null <<EOF
[Unit]
Description=Run the SEO autopilot daily

[Timer]
OnCalendar=*-*-* 07:00
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo tee /etc/systemd/system/seo-monitor.service >/dev/null <<EOF
[Unit]
Description=Kriyon website watch (hourly, no changes)

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$APP_DIR
Environment=HOME=$RUN_HOME
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python -m app.cli monitor
SuccessExitStatus=1
EOF

sudo tee /etc/systemd/system/seo-monitor.timer >/dev/null <<EOF
[Unit]
Description=Check the website every hour

[Timer]
OnCalendar=hourly
RandomizedDelaySec=300
Persistent=true

[Install]
WantedBy=timers.target
EOF

sudo tee /etc/systemd/system/seo-server-watch.service >/dev/null <<EOF
[Unit]
Description=Kriyon server watch (disk, CPU, memory)

[Service]
Type=oneshot
User=$RUN_USER
WorkingDirectory=$APP_DIR
Environment=HOME=$RUN_HOME
EnvironmentFile=$APP_DIR/.env
ExecStart=$APP_DIR/.venv/bin/python -m app.cli monitor --server-only
SuccessExitStatus=1
EOF

sudo tee /etc/systemd/system/seo-server-watch.timer >/dev/null <<EOF
[Unit]
Description=Check server disk, CPU and memory every 10 minutes

[Timer]
OnCalendar=*:0/10
Persistent=true

[Install]
WantedBy=timers.target
EOF

echo "==> Log size limit"
# Keep system logs from filling the small disk.
sudo mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nSystemMaxUse=200M\n' | sudo tee /etc/systemd/journald.conf.d/size.conf >/dev/null
sudo systemctl restart systemd-journald

echo "==> HTTPS (Caddy)"
sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
$DOMAIN {
    encode gzip
    reverse_proxy 127.0.0.1:8000
}
EOF

sudo systemctl daemon-reload
sudo systemctl enable --now seo-bot-web.service
sudo systemctl restart seo-bot-web.service
sudo systemctl enable --now seo-autopilot.timer
sudo systemctl enable --now seo-monitor.timer
sudo systemctl enable --now seo-server-watch.timer
sudo systemctl restart caddy

echo
echo "============================================================"
echo " Done. Dashboard: https://$DOMAIN"
echo " (HTTPS starts working once the DNS record for $DOMAIN points to this server.)"
if [[ -n "$NEW_PASSWORD" ]]; then
  echo
  echo " Login:    admin"
  echo " Password: $NEW_PASSWORD"
  echo " Save this password now. It's also in $APP_DIR/.env (SEO_BOT_PASSWORD)."
fi
echo
echo " Next:"
echo "  1. Log in to Claude Code once:  $CLAUDE_BIN setup-token"
echo "     and put the token in .env as CLAUDE_CODE_OAUTH_TOKEN=..."
echo "  2. Fill in ODOO_API_KEY (and SMTP settings) in .env:  nano $APP_DIR/.env"
echo "  3. Apply settings:  sudo systemctl restart seo-bot-web"
echo "  4. Preview run:     cd $APP_DIR && set -a && . ./.env && set +a && .venv/bin/python -m app.cli autopilot --dry-run"
echo "  Schedules:          systemctl list-timers 'seo-*'"
echo "  (Autopilot: daily 07:00, articles Mon+Thu, report Mondays. Website watch: hourly. Server disk/CPU/memory: every 10 min.)"
echo "============================================================"
