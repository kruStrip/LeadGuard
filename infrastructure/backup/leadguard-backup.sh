#!/usr/bin/env bash
# Daily logical backup of the LeadGuard PostgreSQL database.
#
# Produces a custom-format dump plus a SHA-256 checksum, verifies the archive
# table of contents, and prunes files older than BACKUP_RETENTION_DAYS.
#
# Runs as root from leadguard-backup.service. The DSN file must be readable by
# root only and contain a role allowed to read every table (the migrate role).
#
# This is a SAME-HOST backup: it protects against operator mistakes and app
# corruption, not against loss of the VM disk. Off-site copies are a separate,
# currently blocked decision (Object Storage is not provisioned).
#
# Usage:
#   leadguard-backup.sh
#
# Environment:
#   BACKUP_DIR             (default /var/backups/leadguard)
#   BACKUP_RETENTION_DAYS  (default 14)
#   BACKUP_DSN_FILE        (default /root/leadguard-migrate.dsn)
set -euo pipefail
umask 077

backup_dir="${BACKUP_DIR:-/var/backups/leadguard}"
retention_days="${BACKUP_RETENTION_DAYS:-14}"
dsn_file="${BACKUP_DSN_FILE:-/root/leadguard-migrate.dsn}"

if [[ ! -r "$dsn_file" ]]; then
  echo "backup failed: cannot read DSN file $dsn_file" >&2
  exit 1
fi
if ! [[ "$retention_days" =~ ^[0-9]+$ ]] || (( retention_days < 1 )); then
  echo "backup failed: invalid BACKUP_RETENTION_DAYS=$retention_days" >&2
  exit 1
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

sha256sum "$dump" > "$dump.sha256"
size_bytes="$(stat -c %s "$dump")"

# Prune old dumps and their checksums together.
find "$backup_dir" -maxdepth 1 -type f \
  \( -name 'leadguard-*.dump' -o -name 'leadguard-*.dump.sha256' \) \
  -mtime "+$retention_days" -delete

echo "backup ok: file=$dump size_bytes=$size_bytes sha256=$(cut -d' ' -f1 "$dump.sha256") retention_days=$retention_days"