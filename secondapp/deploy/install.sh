#!/usr/bin/env bash
# Install the second application on the LeadGuard VM.
# Run as root on the VM from a checkout of this repository:
#   sudo bash secondapp/deploy/install.sh
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_SRC="$(cd "$SCRIPT_DIR/.." && pwd)"
NGINX_CONF=/etc/nginx/sites-enabled/leadguard.conf
BACKUP=/etc/nginx/leadguard.conf.bak-secondapp-$(date +%Y%m%d%H%M%S)

echo "== 1. service account =="
if ! id -u secondapp >/dev/null 2>&1; then
  useradd --system --no-create-home --shell /usr/sbin/nologin secondapp
fi
id secondapp

echo "== 2. install application files =="
install -d -m 0755 -o root -g root /opt/secondapp /opt/secondapp/static
install -m 0644 -o root -g root "$APP_SRC/app.py" /opt/secondapp/app.py
install -m 0644 -o root -g root "$APP_SRC/static/style.css" /opt/secondapp/static/style.css
install -m 0644 -o root -g root "$SCRIPT_DIR/secondapp.service" /etc/systemd/system/secondapp.service
install -m 0644 -o root -g root "$SCRIPT_DIR/secondapp-location.conf" /etc/nginx/snippets/secondapp-location.conf
chown -R root:root /opt/secondapp
ls -l /opt/secondapp /opt/secondapp/static

echo "== 3. add Nginx include (one-time, backed up) =="
cp -a "$NGINX_CONF" "$BACKUP"
python3 - "$NGINX_CONF" <<'PY'
from pathlib import Path
import sys

path = Path(sys.argv[1])
text = path.read_text(encoding="utf-8")
include = "    include /etc/nginx/snippets/secondapp-location.conf;\n"
needle = "    location / {\n"
if include not in text:
    idx = text.rfind(needle)
    if idx < 0:
        raise SystemExit("anchor 'location / {' not found")
    text = text[:idx] + include + text[idx:]
    path.write_text(text, encoding="utf-8")
    print("include inserted before the last 'location / {'")
else:
    print("include already present")
PY
echo "backup: $BACKUP"

echo "== 4. validate Nginx =="
if ! nginx -t; then
  echo "nginx -t failed; restoring $BACKUP" >&2
  cp -a "$BACKUP" "$NGINX_CONF"
  exit 1
fi

echo "== 5. start service and reload Nginx =="
systemctl daemon-reload
systemctl enable --now secondapp.service
systemctl reload nginx

sleep 1
echo "== 6. local checks =="
ss -lntp | grep -E ':8001|:443' || true
systemctl --no-pager --full status secondapp.service --lines=4 | sed -n '1,20p'
echo "--- local API ---"
curl -fsS http://127.0.0.1:8001/api/health
echo
echo "--- local HTML headers ---"
curl -fsSI http://127.0.0.1:8001/ | sed -n '1,12p'

echo "== 7. public checks =="
curl -fsS -o /dev/null -w 'GET https://leadguard.kotelnikova-ek.ru/second/ -> %{http_code}\n' https://leadguard.kotelnikova-ek.ru/second/
curl -fsS https://leadguard.kotelnikova-ek.ru/second/api/health
echo

echo "== 8. LeadGuard still healthy =="
curl -fsS -o /dev/null -w 'GET https://leadguard.kotelnikova-ek.ru/app/login -> %{http_code}\n' https://leadguard.kotelnikova-ek.ru/app/login
curl -fsS -o /dev/null -w 'GET https://leadguard.kotelnikova-ek.ru/health/ready -> %{http_code}\n' https://leadguard.kotelnikova-ek.ru/health/ready

echo "== done =="
