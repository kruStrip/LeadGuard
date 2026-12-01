#!/usr/bin/env bash
# Point-in-time recovery rehearsal for LeadGuard.
#
# Downloads the newest off-site base backup and the archived WAL chain, restores
# them into a throwaway PostgreSQL cluster on a separate port, recovers to the
# requested timestamp, runs a verification query, and stops the cluster.
#
# This proves that the base backup + WAL objects in Object Storage are actually
# restorable. It never touches the live cluster or its data directory.
#
# Usage:
#   leadguard-pitr-rehearsal.sh '<recovery_target_time>' '<verification_sql>'
#
# Example:
#   leadguard-pitr-rehearsal.sh '2026-12-01 19:39:30+00' \
#     "select count(*) from pitr_probe where note = 'pitr-marker-20261201'"
#
# Environment:
#   PITR_WORK_DIR        (default /var/backups/postgres-pitr)
#   PITR_PORT            (default 55432)
#   PITR_KEEP_DATA       (default 0; set 1 to keep the restored data directory)
#   BASE_S3_BUCKET       (default leadguard-offsite-b1g1dkpiqk5a1e82n84t)
#   BASE_S3_PREFIX       (default base)
#   WAL_S3_PREFIX        (default wal)
#   BACKUP_S3_SECRET     (default leadguard-backup-s3)

set -euo pipefail
umask 077

target_time="${1:-}"
verify_sql="${2:-select 1}"
if [[ -z "$target_time" ]]; then
  echo "usage: $0 '<recovery_target_time>' ['<verification_sql>']" >&2
  exit 2
fi
if [[ $EUID -ne 0 ]]; then
  echo "rehearsal must run as root" >&2
  exit 2
fi

work_root="${PITR_WORK_DIR:-/var/backups/postgres-pitr}"
port="${PITR_PORT:-55432}"
keep_data="${PITR_KEEP_DATA:-0}"
bucket="${BASE_S3_BUCKET:-leadguard-offsite-b1g1dkpiqk5a1e82n84t}"
base_prefix="${BASE_S3_PREFIX:-base}"
wal_prefix="${WAL_S3_PREFIX:-wal}"
secret="${BACKUP_S3_SECRET:-leadguard-backup-s3}"
endpoint="${S3_ENDPOINT:-https://storage.yandexcloud.net}"
aws_bin="${AWS_BIN:-/opt/awscli/bin/aws}"
pg_bin="${PG_BIN:-/usr/lib/postgresql/16/bin}"
pg_ctl="$pg_bin/pg_ctl"
psql="$pg_bin/psql"

for tool in "$aws_bin" "$pg_ctl" "$psql" jq curl; do
  [[ -x "$tool" || "$tool" == "jq" || "$tool" == "curl" ]] || {
    echo "missing required tool: $tool" >&2
    exit 1
  }
done

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
work="$work_root/$stamp-$$"
download="$work/download"
data="$work/data"
wal_dir="$work/wal"
socket="$work/socket"

install -d -m 0700 -o postgres -g postgres "$work_root"
install -d -m 0700 -o postgres -g postgres "$work"
install -d -m 0700 "$download"
install -d -m 0700 -o postgres -g postgres "$wal_dir"
install -d -m 0700 -o postgres -g postgres "$socket"

cleanup() {
  if [[ -d "$data" ]]; then
    runuser -u postgres -- "$pg_ctl" -D "$data" -m immediate stop >/dev/null 2>&1 || true
  fi
  if [[ "$keep_data" != "1" ]]; then
    rm -rf "$data" "$wal_dir" "$download" "$socket"
  fi
}
trap cleanup EXIT

iam_token="$(curl -sS --fail -H 'Metadata-Flavor: Google' \
  http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token \
  | jq -er '.access_token')"
[[ -n "$iam_token" ]] || { echo "no IAM token from metadata" >&2; exit 1; }
payload="$(YC_TOKEN="$iam_token" yc lockbox payload get --name "$secret" --format json)"
AWS_ACCESS_KEY_ID="$(jq -er '.entries[] | select(.key == "access_key_id") | .text_value' <<<"$payload")"
AWS_SECRET_ACCESS_KEY="$(jq -er '.entries[] | select(.key == "secret_key") | .text_value' <<<"$payload")"
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION=ru-central1
unset payload iam_token

aws_s3() { "$aws_bin" --endpoint-url "$endpoint" "$@"; }

base_stamp="$(aws_s3 s3api list-objects-v2 --bucket "$bucket" --prefix "$base_prefix/" \
  --query 'Contents[].Key' --output text \
  | tr '\t' '\n' \
  | sed -nE "s|^$base_prefix/([0-9]{8}T[0-9]{6}Z)/base\.tar\.gz$|\1|p" \
  | sort -r | head -n 1)"
[[ -n "$base_stamp" ]] || { echo "no base backup found under $base_prefix/" >&2; exit 1; }

base_key="$base_prefix/$base_stamp"
echo "rehearsal: base=$base_key target_time=$target_time port=$port"

for name in base.tar.gz pg_wal.tar.gz backup_manifest SHA256SUMS; do
  aws_s3 s3 cp "s3://$bucket/$base_key/$name" "$download/$name" --only-show-errors
done
( cd "$download" && sha256sum -c SHA256SUMS )

aws_s3 s3 cp "s3://$bucket/$wal_prefix/" "$wal_dir/" --recursive --only-show-errors
wal_count="$(find "$wal_dir" -maxdepth 1 -type f | wc -l)"
echo "rehearsal: wal_segments=$wal_count"

install -d -m 0700 -o postgres -g postgres "$data"
tar -xzf "$download/base.tar.gz" -C "$data"
install -d -m 0700 -o postgres -g postgres "$data/pg_wal"
tar -xzf "$download/pg_wal.tar.gz" -C "$data/pg_wal"
chown -R postgres:postgres "$data" "$wal_dir" "$socket"
chmod 0644 "$wal_dir"/* 2>/dev/null || true

cat > "$data/pg_hba.conf" <<'EOF'
local   all             all                                     trust
local   replication     all                                     trust
host    all             all             127.0.0.1/32            trust
host    all             all             ::1/128                 trust
EOF
: > "$data/pg_ident.conf"
cat > "$data/postgresql.conf" <<EOF
data_directory = '$data'
hba_file = '$data/pg_hba.conf'
ident_file = '$data/pg_ident.conf'
port = $port
unix_socket_directories = '$socket'
listen_addresses = ''
shared_buffers = 128MB
max_connections = 100
log_min_messages = warning
EOF

# postgresql.auto.conf is read after postgresql.conf and wins, so put the
# recovery directives there. The base backup carries a copy from the source.
{
  echo "restore_command = 'cp $wal_dir/%f %p'"
  echo "recovery_target_time = '$target_time'"
  echo "recovery_target_action = 'promote'"
  echo "recovery_target_inclusive = on"
} >> "$data/postgresql.auto.conf"
: > "$data/recovery.signal"
chown postgres:postgres "$data/pg_hba.conf" "$data/pg_ident.conf" \
  "$data/postgresql.conf" "$data/postgresql.auto.conf" "$data/recovery.signal"
chmod 0600 "$data/pg_hba.conf" "$data/pg_ident.conf" \
  "$data/postgresql.conf" "$data/postgresql.auto.conf" "$data/recovery.signal"

log_file="$work/postgres.log"
if ! runuser -u postgres -- "$pg_ctl" -D "$data" -l "$log_file" -w -t 120 start; then
  echo "rehearsal: cluster failed to start" >&2
  tail -n 40 "$log_file" >&2 || true
  exit 1
fi

recovered=0
for _ in $(seq 1 120); do
  state="$(runuser -u postgres -- "$psql" -h "$socket" -p "$port" -d postgres \
    -Atc "select pg_is_in_recovery()" 2>/dev/null || true)"
  if [[ "$state" == "f" ]]; then
    recovered=1
    break
  fi
  sleep 1
done
if [[ "$recovered" != "1" ]]; then
  echo "rehearsal: recovery did not finish in 120s" >&2
  tail -n 40 "$log_file" >&2 || true
  exit 1
fi

result="$(runuser -u postgres -- "$psql" -h "$socket" -p "$port" -d leadguard \
  -Atc "$verify_sql")"
echo "rehearsal ok: target_time=$target_time result=$result"

{
  echo "base=$base_key"
  echo "target_time=$target_time"
  echo "wal_segments=$wal_count"
  echo "verification_sql=$verify_sql"
  echo "result=$result"
  echo "timestamp=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
} > "$work/result.txt"