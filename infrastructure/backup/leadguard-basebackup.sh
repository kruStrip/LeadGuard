#!/usr/bin/env bash
# Daily physical base backup for point-in-time recovery.
#
# Creates a tar-format, gzip-compressed base backup with streamed WAL, verifies
# the files, uploads them to Yandex Object Storage (same bucket as the logical
# dumps and the archived WAL chain), verifies remote sizes, and prunes old
# local and off-site base backups.
#
# A base backup is required to replay the WAL archived by
# leadguard-wal-upload.sh. The logical pg_dump backup remains the primary,
# simpler restore path; this one enables PITR to the last archived segment.
#
# Runs as root from leadguard-basebackup.service. pg_basebackup itself runs as
# the postgres OS user over the local peer socket. Object Storage credentials
# come from Lockbox via the VM metadata IAM token and never touch the disk.
#
# Usage:
#   leadguard-basebackup.sh
#
# Environment:
#   BASE_DIR                  (default /var/backups/postgres-base)
#   BASE_LOCAL_RETENTION_DAYS (default 3)
#   BASE_S3_BUCKET            (default empty: off-site copy disabled)
#   BASE_S3_PREFIX            (default base)
#   BASE_S3_RETENTION_DAYS    (default 14)
#   BASE_S3_SECRET            (default leadguard-backup-s3)

set -euo pipefail
umask 077

base_dir="${BASE_DIR:-/var/backups/postgres-base}"
local_retention_days="${BASE_LOCAL_RETENTION_DAYS:-3}"
bucket="${BASE_S3_BUCKET:-}"
prefix="${BASE_S3_PREFIX:-base}"
retention_days="${BASE_S3_RETENTION_DAYS:-14}"
secret="${BASE_S3_SECRET:-leadguard-backup-s3}"
endpoint="${BASE_S3_ENDPOINT:-https://storage.yandexcloud.net}"
aws_bin="${AWS_BIN:-/opt/awscli/bin/aws}"
pg_basebackup_bin="${PG_BASEBACKUP_BIN:-/usr/lib/postgresql/16/bin/pg_basebackup}"

if [[ ! -x "$pg_basebackup_bin" ]]; then
  echo "basebackup failed: pg_basebackup not found at $pg_basebackup_bin" >&2
  exit 1
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dest="$base_dir/$stamp"
install -d -m 0700 -o postgres -g postgres "$base_dir"
install -d -m 0700 -o postgres -g postgres "$dest"

trap 'rm -rf "$dest"' ERR

echo "basebackup starting: dest=$dest"
runuser -u postgres -- "$pg_basebackup_bin" \
  --pgdata="$dest" \
  --format=tar \
  --gzip \
  --wal-method=stream \
  --checkpoint=fast \
  --label="leadguard-$stamp" \
  --progress \
  --no-password

for required in base.tar.gz pg_wal.tar.gz backup_manifest; do
  if [[ ! -s "$dest/$required" ]]; then
    echo "basebackup failed: missing or empty $dest/$required" >&2
    exit 1
  fi
done

( cd "$dest" && sha256sum base.tar.gz pg_wal.tar.gz backup_manifest > SHA256SUMS )
base_bytes="$(stat -c %s "$dest/base.tar.gz")"
wal_bytes="$(stat -c %s "$dest/pg_wal.tar.gz")"
trap - ERR

# Keep a short local window for a fast restore rehearsal; off-site is the
# durable copy. The logical dump keeps its own, longer local retention.
find "$base_dir" -mindepth 1 -maxdepth 1 -type d -mtime "+$local_retention_days" \
  -exec rm -rf {} +

echo "basebackup ok: dir=$dest base_bytes=$base_bytes wal_bytes=$wal_bytes"

if [[ -z "$bucket" ]]; then
  echo "basebackup offsite skipped: BASE_S3_BUCKET is not set"
  exit 0
fi
if [[ ! -x "$aws_bin" ]]; then
  echo "basebackup failed: awscli not found at $aws_bin" >&2
  exit 1
fi
if ! [[ "$retention_days" =~ ^[0-9]+$ ]] || (( retention_days < 1 )); then
  echo "basebackup failed: invalid BASE_S3_RETENTION_DAYS=$retention_days" >&2
  exit 1
fi

iam_token="$(curl -sS --fail -H 'Metadata-Flavor: Google' \
  http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token \
  | jq -er '.access_token')"
if [[ -z "$iam_token" ]]; then
  echo "basebackup failed: no IAM token from metadata" >&2
  exit 1
fi
payload="$(YC_TOKEN="$iam_token" yc lockbox payload get --name "$secret" --format json)"
AWS_ACCESS_KEY_ID="$(jq -er '.entries[] | select(.key == "access_key_id") | .text_value' <<<"$payload")"
AWS_SECRET_ACCESS_KEY="$(jq -er '.entries[] | select(.key == "secret_key") | .text_value' <<<"$payload")"
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION=ru-central1
unset payload iam_token

aws_s3() { "$aws_bin" --endpoint-url "$endpoint" "$@"; }

for name in base.tar.gz pg_wal.tar.gz backup_manifest SHA256SUMS; do
  key="$prefix/$stamp/$name"
  local_bytes="$(stat -c %s "$dest/$name")"
  aws_s3 s3 cp "$dest/$name" "s3://$bucket/$key" --only-show-errors
  remote_bytes="$(aws_s3 s3api head-object --bucket "$bucket" --key "$key" \
    --query ContentLength --output text)"
  if [[ "$remote_bytes" != "$local_bytes" ]]; then
    echo "basebackup failed: $key remote $remote_bytes != local $local_bytes" >&2
    exit 1
  fi
  echo "basebackup uploaded: key=$key bytes=$local_bytes"
done

cutoff_epoch="$(( $(date -u +%s) - retention_days * 86400 ))"
pruned=0
while read -r key last_modified; do
  [[ -z "$key" || "$key" == "None" ]] && continue
  last_epoch="$(date -u -d "$last_modified" +%s 2>/dev/null || echo 0)"
  (( last_epoch == 0 || last_epoch >= cutoff_epoch )) && continue
  aws_s3 s3 rm "s3://$bucket/$key" --only-show-errors
  pruned=$(( pruned + 1 ))
done < <(aws_s3 s3api list-objects-v2 --bucket "$bucket" --prefix "$prefix/" \
  --query 'Contents[].[Key,LastModified]' --output text 2>/dev/null || true)

unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
echo "basebackup offsite ok: bucket=$bucket prefix=$prefix/$stamp pruned=$pruned retention_days=$retention_days"