#!/usr/bin/env bash
# Controlled release: install a reviewed commit, migrate, restart, smoke test.
# Never destructive; a schema rollback is a separate, manual decision.
#
# Usage:
#   sudo SMOKE_PASSWORD='...' scripts/deploy.sh <git-ref> --yes
#
# Environment:
#   APP_DIR=/opt/leadguard
#   APP_USER=leadguard          # owner of the checkout, venv and application files
#   VENV_DIR=$APP_DIR/.venv
#   ENV_FILE=/etc/leadguard/leadguard.env
#   MIGRATE_DSN_FILE=/root/leadguard-migrate.dsn
#   SMOKE_PASSWORD              # required: password of the smoke-test admin
#   SMOKE_BASE_URL              # optional: default http://127.0.0.1:8000;
#                               # use https://<domain> when cookies are Secure
#   SERVICE_NAMES="leadguard-api leadguard-publisher leadguard-delivery leadguard-reconcile leadguard-checks leadguard-alerts"
set -euo pipefail

app_dir="${APP_DIR:-/opt/leadguard}"
app_user="${APP_USER:-leadguard}"
venv_dir="${VENV_DIR:-$app_dir/.venv}"
env_file="${ENV_FILE:-/etc/leadguard/leadguard.env}"
migrate_dsn_file="${MIGRATE_DSN_FILE:-/root/leadguard-migrate.dsn}"
ref="${1:-}"
confirm="${2:-}"

if [[ -z "$ref" || "$confirm" != "--yes" ]]; then
  echo "usage: $0 <git-ref> --yes" >&2
  exit 2
fi
if [[ -z "${SMOKE_PASSWORD:-}" ]]; then
  echo "SMOKE_PASSWORD is required for the post-deploy smoke test" >&2
  exit 2
fi

if [[ $EUID -eq 0 ]]; then
  as_app() { runuser -u "$app_user" -- "$@"; }
  as_root() { "$@"; }
else
  as_app() { "$@"; }
  as_root() { sudo "$@"; }
fi

cd "$app_dir"
echo "current release: $(as_app git rev-parse --short HEAD)"

echo "NOTE: take and verify a backup before deploying any migration."
if [[ -n "${BACKUP_SOURCE_DSN:-}" && -n "${BACKUP_TARGET_DSN:-}" ]]; then
  "$app_dir/scripts/backup_check.sh"
fi

as_app git fetch --tags --prune origin

# A branch name means the freshly fetched remote branch, not a stale local ref.
if as_app git rev-parse --verify --quiet "refs/remotes/origin/$ref^{commit}" >/dev/null; then
  target_commit="$(as_app git rev-parse --verify "refs/remotes/origin/$ref^{commit}")"
else
  target_commit="$(as_app git rev-parse --verify "$ref^{commit}")"
fi
target="$(as_app git rev-parse --short "$target_commit")"
echo "target release:  $target"

as_app git checkout --detach "$target_commit"

as_app "$venv_dir/bin/python" -m pip install --upgrade --no-input -e "$app_dir"

# Load application settings for the smoke test and the migration URL. The
# application role cannot run DDL, so migrations use the dedicated DSN file.
if [[ -r "$env_file" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$env_file"
  set +a
fi

# Runtime secrets (document S3 keys, GigaChat key) live on tmpfs and are
# produced by leadguard-secrets.service. The CLI validates the production
# configuration, so the migration needs them in its environment even though it
# does not touch object storage. Refresh them first so a rotated Lockbox
# version is picked up, then source the file for this shell only.
if systemctl list-unit-files leadguard-secrets.service --no-legend 2>/dev/null | grep -q .; then
  as_root systemctl start leadguard-secrets.service
fi
runtime_env_file="${RUNTIME_ENV_FILE:-/run/leadguard/runtime.env}"
if [[ -r "$runtime_env_file" ]]; then
  set -a
  # shellcheck disable=SC1090
  . "$runtime_env_file"
  set +a
else
  echo "deploy failed: $runtime_env_file is unreadable; runtime secrets were not fetched" >&2
  exit 1
fi
if [[ -r "$migrate_dsn_file" ]]; then
  ALEMBIC_DATABASE_URL="$(tr -d '\r\n' < "$migrate_dsn_file")"
  export ALEMBIC_DATABASE_URL
fi
if [[ -z "${ALEMBIC_DATABASE_URL:-}" ]]; then
  echo "migration failed: ALEMBIC_DATABASE_URL is not set and $migrate_dsn_file is unreadable" >&2
  exit 1
fi

as_app env ALEMBIC_DATABASE_URL="$ALEMBIC_DATABASE_URL" \
  "$venv_dir/bin/python" -m app.cli migrate

default_services="leadguard-api leadguard-publisher leadguard-delivery leadguard-reconcile leadguard-checks"
if systemctl list-unit-files leadguard-alerts.service --no-legend 2>/dev/null | grep -q .; then
  default_services="$default_services leadguard-alerts"
fi
services="${SERVICE_NAMES:-$default_services}"
for service in $services; do
  as_root systemctl restart "$service"
done

sleep 3
for service in $services; do
  if ! systemctl is-active --quiet "$service"; then
    echo "service failed: $service" >&2
    as_root journalctl -u "$service" -n 50 --no-pager >&2
    exit 1
  fi
done

smoke_args=(--base-url "${SMOKE_BASE_URL:-http://127.0.0.1:8000}" --password "$SMOKE_PASSWORD")
if [[ -n "${METRICS_TOKEN:-}" ]]; then
  # The public site deliberately 404s /metrics; check the exporter on loopback.
  smoke_args+=(--metrics-token "$METRICS_TOKEN" --metrics-base-url "http://127.0.0.1:8000")
fi
as_app "$venv_dir/bin/python" scripts/smoke_test.py "${smoke_args[@]}"
echo "release $target deployed and smoke-tested"