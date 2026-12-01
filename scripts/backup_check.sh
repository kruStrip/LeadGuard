#!/usr/bin/env bash
# Backup verification drill: dump PostgreSQL, restore into a prepared EMPTY
# database, compare critical row counts and print a SHA-256 of the dump.
#
# This does not create or delete databases. The restore target must be an
# isolated, empty database prepared for the drill.
#
# Usage:
#   SOURCE_DSN='postgresql://user:pass@host:5432/leadguard' \
#   TARGET_DSN='postgresql://user:pass@host:5432/leadguard_restore' \
#   scripts/backup_check.sh
set -euo pipefail

source_dsn="${SOURCE_DSN:-}"
target_dsn="${TARGET_DSN:-}"

if [[ -z "$source_dsn" || -z "$target_dsn" ]]; then
  echo "SOURCE_DSN and TARGET_DSN are required" >&2
  exit 2
fi
if [[ "$source_dsn" == "$target_dsn" ]]; then
  echo "refusing to restore into the source database" >&2
  exit 2
fi

workdir="${BACKUP_WORKDIR:-$(mktemp -d -t leadguard-backup-XXXXXX)}"
mkdir -p "$workdir"
dump="$workdir/leadguard.dump"
stamp="$(date -u +%Y%m%dT%H%M%SZ)"

echo "dumping schema and data to $dump"
pg_dump --format=custom --no-owner --no-privileges --file="$dump" "$source_dsn"
sha256sum "$dump" | tee "$workdir/leadguard.dump.sha256"

echo "restoring into the prepared empty target"
pg_restore --clean --if-exists --no-owner --no-privileges --dbname="$target_dsn" "$dump"

counts() {
  local dsn="$1"
  psql "$dsn" -At -F',' -c "
    SELECT 'leads', count(*) FROM leads
    UNION ALL SELECT 'outbox', count(*) FROM outbox
    UNION ALL SELECT 'delivery_attempts', count(*) FROM delivery_attempts
    UNION ALL SELECT 'documents', count(*) FROM documents
    UNION ALL SELECT 'checks', count(*) FROM checks
    UNION ALL SELECT 'audit_logs', count(*) FROM audit_logs
    UNION ALL SELECT 'companies', count(*) FROM companies
    ORDER BY 1;"
}

source_counts="$(counts "$source_dsn")"
target_counts="$(counts "$target_dsn")"

echo "source counts:"
echo "$source_counts"
echo "restored counts:"
echo "$target_counts"

if [[ "$source_counts" != "$target_counts" ]]; then
  echo "RESTORE VERIFICATION FAILED: row counts differ" >&2
  exit 1
fi

cat > "$workdir/report.json" <<JSON
{
  "verified_at": "$stamp",
  "dump_sha256_file": "$workdir/leadguard.dump.sha256",
  "counts_match": true,
  "tables": ["leads", "outbox", "delivery_attempts", "documents", "checks", "audit_log", "companies"]
}
JSON

echo "RESTORE VERIFIED: critical row counts match"
echo "report: $workdir/report.json"
