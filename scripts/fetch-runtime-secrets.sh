#!/usr/bin/env bash
# Fetch runtime application secrets from Yandex Lockbox into a tmpfs file.
#
# Runs as root from leadguard-secrets.service before the API starts. Values are
# written to /run/leadguard/runtime.env (0600, owner leadguard) and are never
# printed, passed in argv, or stored on persistent disk.
#
# Environment:
#   DOCUMENTS_S3_SECRET  (default leadguard-documents-s3)
#   GIGACHAT_SECRET      (default leadguard-gigachat)
#   RUNTIME_ENV_FILE     (default /run/leadguard/runtime.env)
set -euo pipefail
umask 077

documents_secret="${DOCUMENTS_S3_SECRET:-leadguard-documents-s3}"
gigachat_secret="${GIGACHAT_SECRET:-leadguard-gigachat}"
runtime_dir="/run/leadguard"
runtime_file="${RUNTIME_ENV_FILE:-$runtime_dir/runtime.env}"

fail() { echo "secrets fetch failed: $*" >&2; exit 1; }

install -d -m 0750 -o root -g leadguard "$runtime_dir"

iam_token="$(curl -sS --fail -H 'Metadata-Flavor: Google' \
  http://169.254.169.254/computeMetadata/v1/instance/service-accounts/default/token \
  | jq -er '.access_token')"
[[ -n "$iam_token" ]] || fail "no IAM token from metadata"

payload="$(YC_TOKEN="$iam_token" yc lockbox payload get --name "$documents_secret" --format json)" \
  || fail "cannot read Lockbox secret $documents_secret"

access_key="$(jq -er '.entries[] | select(.key == "access_key_id") | .text_value' <<<"$payload")"
secret_key="$(jq -er '.entries[] | select(.key == "secret_key") | .text_value' <<<"$payload")"

# EnvironmentFile has no escaping: accept only base64-like key material.
[[ "$access_key" =~ ^[A-Za-z0-9+/=_-]+$ ]] || fail "access key has unexpected characters"
[[ "$secret_key" =~ ^[A-Za-z0-9+/=_-]+$ ]] || fail "secret key has unexpected characters"

tmp="$(mktemp "$runtime_dir/.runtime.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
{
  printf 'S3_ACCESS_KEY_ID=%s\n' "$access_key"
  printf 'S3_SECRET_ACCESS_KEY=%s\n' "$secret_key"

  # The GigaChat key is optional until the cloud model is enabled.
  if gigachat_payload="$(YC_TOKEN="$iam_token" yc lockbox payload get \
      --name "$gigachat_secret" --format json 2>/dev/null)"; then
    gigachat_key="$(jq -er '.entries[] | select(.key == "auth_key") | .text_value' <<<"$gigachat_payload")"
    [[ "$gigachat_key" =~ ^[A-Za-z0-9+/=_-]+$ ]] || fail "GigaChat key has unexpected characters"
    printf 'GIGACHAT_AUTH_KEY=%s\n' "$gigachat_key"
    unset gigachat_payload gigachat_key
  fi
} >"$tmp"
unset payload access_key secret_key iam_token

chown leadguard:leadguard "$tmp"
chmod 0600 "$tmp"
mv -f "$tmp" "$runtime_file"
trap - EXIT
echo "runtime secrets refreshed from Lockbox"