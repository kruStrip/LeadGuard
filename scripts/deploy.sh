#!/usr/bin/env bash
# Controlled release: install a reviewed commit, migrate, restart, smoke test.
# Never destructive; a schema rollback is a separate, manual decision.
#
# Usage:
#   sudo scripts/deploy.sh <git-ref> --yes
#
# Environment:
#   APP_DIR=/opt/leadguard
#   VENV_DIR=$APP_DIR/.venv
#   SERVICE_NAMES="leadguard-api leadguard-publisher leadguard-delivery leadguard-reconcile leadguard-checks"
set -euo pipefail

app_dir="${APP_DIR:-/opt/leadguard}"
venv_dir="${VENV_DIR:-$app_dir/.venv}"
ref="${1:-}"
confirm="${2:-}"

if [[ -z "$ref" || "$confirm" != "--yes" ]]; then
  echo "usage: $0 <git-ref> --yes" >&2
  exit 2
fi

cd "$app_dir"
echo "current release: $(git rev-parse --short HEAD)"
echo "target release:  $(git rev-parse --short "$ref")"

echo "NOTE: take and verify a backup before deploying any migration."
if [[ -n "${BACKUP_SOURCE_DSN:-}" && -n "${BACKUP_TARGET_DSN:-}" ]]; then
  "$app_dir/scripts/backup_check.sh"
fi

git fetch --tags --prune
git checkout --detach "$ref"

"$venv_dir/bin/python" -m pip install --upgrade --no-input -e "$app_dir"
"$venv_dir/bin/python" -m app.cli migrate

services="${SERVICE_NAMES:-leadguard-api leadguard-publisher leadguard-delivery leadguard-reconcile leadguard-checks}"
for service in $services; do
  sudo systemctl restart "$service"
done

sleep 3
for service in $services; do
  if ! systemctl is-active --quiet "$service"; then
    echo "service failed: $service" >&2
    sudo journalctl -u "$service" -n 50 --no-pager >&2
    exit 1
  fi
done

"$venv_dir/bin/python" scripts/smoke_test.py --base-url "http://127.0.0.1:8000"
echo "release $ref deployed and smoke-tested"
