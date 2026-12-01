#!/usr/bin/env bash
# Daily logical backup of the LeadGuard PostgreSQL database, with an off-site
# copy in Yandex Object Storage.
#
# Produces a custom-format dump plus a SHA-256 checksum, verifies the archive
# table of contents, prunes files older than BACKUP_RETENTION_DAYS locally,
# uploads the dump and its checksum to Object Storage, verifies the uploaded
# size, and prunes off-site copies older than BACKUP_S3_RETENTION_DAYS.
#
# Runs as root from leadguard-backup.service. The DSN file must be readable by
# root only and contain a role allowed to read every table (the migrate role).
#
# The VM service account gets its Object Storage static key from Lockbox at
# run time: the key never touches the disk and never appears in argv or logs.
# The VM additionally needs kms/lockbox payload access for that secret.
#
# Usage:
#   leadguard-backup.sh
#
# Environment:
#   BACKUP_DIR               (default /var/backups/leadguard)
#   BACKUP_RETENTION_DAYS    (default 14)
#   BACKUP_DSN_FILE          (default /root/leadguard-migrate.dsn)
#   BACKUP_S3_BUCKET         (default empty: off-site copy disabled)
#   BACKUP_S3_PREFIX         (default postgres)
#   BACKUP_S3_RETENTION_DAYS (default 30)
#   BACKUP_S3_SECRET         (default leadguard-backup-s3)
set -euo pipefail
umask 077

backup_dir="${BACKUP_DIR:-/var/backups/leadguard}"
retention_days="${BACKUP_RETENTION_DAYS:-14}"
dsn_file="${BACKUP_DSN_FILE:-/root/leadguard-migrate.dsn}"

s3_bucket="${BACKUP_S3_BUCKET:-}"
s3_prefix="${BACKUP_S3_PREFIX:-postgres}"
s3_retention_days="${BACKUP_S3_RETENTION_DAYS:-30}"
s3_secret="${BACKUP_S3_SECRET:-leadguard-backup-s3}"
s3_endpoint="${BACKUP_S3_ENDPOINT:-https://storage.yandexcloud.net}"
aws_bin="${AWS_BIN:-/opt/awscli/bin/aws}"

if [[ ! -r "$dsn_file" ]]; then
  echo "backup failed: cannot read DSN file $dsn_file" >&2
  exit 1
fi
if ! [[ "$retention_days" =~ ^[0-9]+$ ]] || (( retention_days < 1 )); then
  echo "backup failed: invalid BACKUP_RETENTION_DAYS=$retention_days" >&2
  exit 1
fi
if [[ -n "$s3_bucket" ]]; then
  if ! [[ "$s3_retention_days" =~ ^[0-9]+$ ]] || (( s3_retention_days < 1 )); then
    echo "backup failed: invalid BACKUP_S3_RETENTION_DAYS=$s3_retention_days" >&2
    exit 1
  fi
  if [[ ! -x "$aws_bin" ]]; then
    echo "backup failed: awscli not found at $aws_bin" >&2
    exit 1
  fi
fi

dsn="$(tr -d '\r\n' < "$dsn_file")"
# The application stores a SQLAlchemy DSN; libpq clients need the plain scheme.
dsn="${dsn/postgresql+psycopg:\/\//postgresql:\/\/}"
if [[ "$dsn" != postgresql://* ]]; then
  echo "backup failed: DSN file must contain a postgresql:// URL" >&2
  exit 1
fi

stamp="$(date -u +%Y%m%dT%H%M%SZ)"
dump="$backup_dir/leadguard-$stamp.dump"

install -d -m 0700 -o root -g root "$backup_dir"

# Never leave a partial dump behind if any step fails.
trap 'rm -f "$dump" "$dump.sha256"' ERR

echo "dumping to $dump"
pg_dump --format=custom --no-owner --no-privileges --file="$dump" "$dsn"

# Integrity: a truncated or corrupt archive fails to produce a table of contents.
pg_restore --list "$dump" > /dev/null

# Store the bare file name so the checksum verifies after an off-site download.
( cd "$backup_dir" && sha256sum "$(basename "$dump")" ) > "$dump.sha256"
size_bytes="$(stat -c %s "$dump")"
sha256="$(cut -d' ' -f1 "$dump.sha256")"

# Prune old dumps and their checksums together.
find "$backup_dir" -maxdepth 1 -type f \
  \( -name 'leadguard-*.dump' -o -name 'leadguard-*.dump.sha256' \) \
  -mtime "+$retention_days" -delete

echo "backup ok: file=$dump size_bytes=$size_bytes sha256=$sha256 retention_days=$retention_days"

if [[ -z "$s3_bucket" ]]; then
  echo "offsite skipped: BACKUP_S3_BUCKET is not set"
  exit 0
fi

# --- Off-site copy ---------------------------------------------------------
# Credentials come from Lockbox, authenticated with the VM metadata token.
iam_token="$(curl -sS --fail -H 'Metadata-Flavor: Google' \
  http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token \
  | jq -er '.access_token')"
if [[ -z "$iam_token" ]]; then
  echo "offsite failed: no IAM token from metadata" >&2
  exit 1
fi

payload="$(YC_TOKEN="$iam_token" yc lockbox payload get --name "$s3_secret" --format json)"
AWS_ACCESS_KEY_ID="$(jq -er '.entries[] | select(.key == "access_key_id") | .text_value' <<<"$payload")"
AWS_SECRET_ACCESS_KEY="$(jq -er '.entries[] | select(.key == "secret_key") | .text_value' <<<"$payload")"
export AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_DEFAULT_REGION=ru-central1
unset payload iam_token

aws_s3() { "$aws_bin" --endpoint-url "$s3_endpoint" "$@"; }

key_prefix="s3://$s3_bucket/$s3_prefix"
dump_key="$key_prefix/$(basename "$dump")"

echo "offsite upload: $dump_key"
aws_s3 s3 cp "$dump" "$dump_key" --only-show-errors
aws_s3 s3 cp "$dump.sha256" "$dump_key.sha256" --only-show-errors

remote_bytes="$(aws_s3 s3api head-object --bucket "$s3_bucket" \
  --key "$s3_prefix/$(basename "$dump")" --query ContentLength --output text)"
if [[ "$remote_bytes" != "$size_bytes" ]]; then
  echo "offsite failed: uploaded size $remote_bytes != local $size_bytes" >&2
  exit 1
fi

# Prune off-site copies older than BACKUP_S3_RETENTION_DAYS. Versioning keeps
# the deleted objects recoverable; the bucket has a 1 GiB quota guard.
cutoff_epoch="$(( $(date -u +%s) - s3_retention_days * 86400 ))"
pruned=0
while read -r key last_modified; do
  [[ -z "$key" || "$key" == "None" ]] && continue
  last_epoch="$(date -u -d "$last_modified" +%s 2>/dev/null || echo 0)"
  (( last_epoch == 0 || last_epoch >= cutoff_epoch )) && continue
  aws_s3 s3 rm "s3://$s3_bucket/$key" --only-show-errors
  pruned=$(( pruned + 1 ))
done < <(aws_s3 s3api list-objects-v2 --bucket "$s3_bucket" --prefix "$s3_prefix/" \
  --query 'Contents[].[Key,LastModified]' --output text 2>/dev/null || true)

unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY
echo "offsite ok: bucket=$s3_bucket key=$s3_prefix/$(basename "$dump") bytes=$remote_bytes sha256=$sha256 pruned=$pruned retention_days=$s3_retention_days"