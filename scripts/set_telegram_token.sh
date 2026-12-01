#!/usr/bin/env bash
# Rotate the Telegram bot token without putting it in shell history or logs.
#
# Run as root on the VM:
#   sudo /opt/leadguard/scripts/set_telegram_token.sh
#
# The token is read with echo disabled, written atomically to
# /etc/leadguard/alerting.env (0640 root:leadguard), and the notifier is
# restarted and asked to send one test message.
set -euo pipefail

env_file="${ALERTING_ENV:-/etc/leadguard/alerting.env}"
python_bin="${LEADGUARD_PYTHON:-/opt/leadguard/.venv/bin/python}"

if [[ $EUID -ne 0 ]]; then
  echo "run as root: sudo $0" >&2
  exit 2
fi
if [[ ! -f "$env_file" ]]; then
  echo "missing $env_file" >&2
  exit 1
fi
if [[ ! -x "$python_bin" ]]; then
  echo "missing interpreter $python_bin" >&2
  exit 1
fi

read -r -s -p "New Telegram bot token (input hidden): " token
echo
if [[ ! "$token" =~ ^[0-9]{6,}:[A-Za-z0-9_-]{20,}$ ]]; then
  echo "token does not look like a Telegram bot token; nothing changed" >&2
  exit 2
fi

tmp="$(mktemp)"
trap 'rm -f "$tmp"; unset token' EXIT
awk -v token="$token" '
  BEGIN { replaced = 0 }
  /^TELEGRAM_BOT_TOKEN=/ { print "TELEGRAM_BOT_TOKEN=" token; replaced = 1; next }
  { print }
  END { if (!replaced) print "TELEGRAM_BOT_TOKEN=" token }
' "$env_file" > "$tmp"

install -o root -g leadguard -m 0640 "$tmp" "$env_file"
unset token
systemctl restart leadguard-alerts

for _ in $(seq 1 10); do
  if systemctl is-active --quiet leadguard-alerts; then
    break
  fi
  sleep 1
done
if ! systemctl is-active --quiet leadguard-alerts; then
  echo "leadguard-alerts failed to start; recent journal:" >&2
  journalctl -u leadguard-alerts -n 20 --no-pager >&2
  exit 1
fi

echo "leadguard-alerts restarted; sending a test message"
runuser -u leadguard -- bash -c \
  "set -a; . '$env_file'; set +a; exec '$python_bin' -m app.modules.notifications.telegram --test-message"