#!/usr/bin/env bash
# Upload completed PostgreSQL WAL segments to Yandex Object Storage.
#
# The leadguard-wal-receive.service runs pg_receivewal, which streams WAL from
# the local cluster into WAL_DIR. This script runs every minute as root, uploads
# only completed segments (pg_receivewal keeps in-flight data in *.partial),
# verifies the remote size, and removes the local copy after a confirmed upload.
#
# Together with the daily base backup this enables point-in-time recovery: the
# base backup plus the archived WAL chain can be replayed up to the last
# uploaded segment (RPO is bounded by the one-minute upload interval).
#
# Object Storage credentials are read from Lockbox with the VM metadata IAM
# token, so the static key never touches the disk, argv, or logs.
#
# Usage:
#   leadguard-wal-upload.sh
#
# Environment:
#   WAL_DIR                  (default /var/lib/leadguard/wal)
#   WAL_S3_BUCKET            (default empty: upload disabled)
#   WAL_S3_PREFIX            (default wal)
#   WAL_S3_RETENTION_DAYS    (default 14)
#   WAL_S3_SECRET            (default leadguard-backup-s3)
#   WAL_PRUNE_MARKER         (default /var/lib/leadguard-wal-prune.last)

set -euo pipefail
umask 077
export LC_ALL=C

wal_dir="${WAL_DIR:-/var/lib/leadguard/wal}"
bucket="${WAL_S3_BUCKET:-}"
prefix="${WAL_S3_PREFIX:-wal}"
retention_days="${WAL_S3_RETENTION_DAYS:-14}"
secret="${WAL_S3_SECRET:-leadguard-backup-s3}"
endpoint="${WAL_S3_ENDPOINT:-https://storage.yandexcloud.net}"
aws_bin="${AWS_BIN:-/opt/awscli/bin/aws}"
prune_marker="${WAL_PRUNE_MARKER:-/var/lib/leadguard-wal-prune.last}"

if [[ -z "$bucket" ]]; then
  echo "wal upload skipped: WAL_S3_BUCKET is not set"
  exit 0
fi
if [[ ! -d "$wal_dir" ]]; then
  echo "wal upload failed: WAL_DIR $wal_dir does not exist" >&2
  exit 1
fi
if ! [[ "$retention_days" =~ ^[0-9]+$ ]] || (( retention_days < 1 )); then
  echo "wal upload failed: invalid WAL_S3_RETENTION_DAYS=$retention_days" >&2
  exit 1
fi
if [[ ! -x "$aws_bin" ]]; then
  echo "wal upload failed: awscli not found at $aws_bin" >&2
  exit 1
fi

mapfile -t segments < <(
  find "$wal_dir" -regextype posix-extended -maxdepth 1 -type f \
    \( -regex '.*/[0-9A-F]{24}' -o -regex '.*/[0-9A-F]{8}\.history' \) \
    -printf '%f\n' | sort
)

if (( ${#segments[@]} == 0 )); then
  echo "wal upload: no completed segments"
  exit 0
fi

iam_token="$(curl -sS --fail -H 'Metadata-Flavor: Google' \
  http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token \
  | jq -er '.access_token')"
if [[ -z "$iam_token" ]]; then
  echo "wal upload failed: no IAM token from metadata" >&2
  exit 1
fi
payload="$(YC_TOKEN="$iam_token" yc lockbox payload get --name "$secret" --format json)"
AWS_ACCESS_KEY_ID="$(jq -er '.entries[] | select(.key == "access_key_id") | .text_value' <<<"$payload")"
AWS_SECRET_ACCESS_KEY="$(jq -er '.entries[] | select(.key == "secret_key") | .text_value' <<<"$payload")"
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION=ru-central1
unset payload iam_token

aws_s3() { "$aws_bin" --endpoint-url "$endpoint" "$@"; }

uploaded=0
for name in "${segments[@]}"; do
  local_path="$wal_dir/$name"
  key="$prefix/$name"
  size_bytes="$(stat -c %s "$local_path")"
  aws_s3 s3 cp "$local_path" "s3://$bucket/$key" --only-show-errors
  remote_bytes="$(aws_s3 s3api head-object --bucket "$bucket" --key "$key" \
    --query ContentLength --output text)"
  if [[ "$remote_bytes" != "$size_bytes" ]]; then
    echo "wal upload failed: $key remote $remote_bytes != local $size_bytes" >&2
    exit 1
  fi
  rm -f "$local_path"
  uploaded=$(( uploaded + 1 ))
  echo "wal uploaded: key=$key bytes=$size_bytes"
done

# Prune off-site WAL at most once a day, while credentials are already loaded.
if [[ ! -f "$prune_marker" ]] \
  || (( $(date -u +%s) - $(stat -c %Y "$prune_marker") >= 86400 )); then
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
  mkdir -p "$(dirname "$prune_marker")"
  touch "$prune_marker"
  echo "wal prune: removed=$pruned retention_days=$retention_days"
fi

unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
echo "wal upload ok: uploaded=$uploaded bucket=$bucket prefix=$prefix"