#!/usr/bin/env bash
# Deploy the external LeadGuard watchdog to Yandex Cloud Functions.
#
# Idempotent: creates the function and the five-minute timer trigger when they
# are missing, then publishes a new function version from handler.py and makes
# sure the trigger service account may invoke it.
#
# Prerequisites (created once, see docs/watchdog.md):
#   - service account      leadguard-watchdog  (lockbox.payloadViewer on the secret)
#   - Lockbox secret       leadguard-watchdog  (TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID,
#                                               optional TELEGRAM_API_IP)
#
# Usage:
#   ./deploy.sh
#
# Environment:
#   FUNCTION_NAME          (default leadguard-watchdog)
#   TRIGGER_NAME           (default leadguard-watchdog-5m)
#   SERVICE_ACCOUNT_NAME   (default leadguard-watchdog)
#   SECRET_NAME            (default leadguard-watchdog)
#   TARGET_URL             (default https://leadguard.kotelnikova-ek.ru/health/ready)
#   WATCHDOG_ENVIRONMENT   (default production)

set -euo pipefail
cd "$(dirname "$0")"

FUNCTION_NAME="${FUNCTION_NAME:-leadguard-watchdog}"
TRIGGER_NAME="${TRIGGER_NAME:-leadguard-watchdog-5m}"
SERVICE_ACCOUNT_NAME="${SERVICE_ACCOUNT_NAME:-leadguard-watchdog}"
SECRET_NAME="${SECRET_NAME:-leadguard-watchdog}"
TARGET_URL="${TARGET_URL:-https://leadguard.kotelnikova-ek.ru/health/ready}"
WATCHDOG_ENVIRONMENT="${WATCHDOG_ENVIRONMENT:-production}"

for tool in yc jq zip; do
  command -v "$tool" >/dev/null || {
    echo "missing required tool: $tool" >&2
    exit 1
  }
done

SA_ID="$(yc iam service-account get --name "$SERVICE_ACCOUNT_NAME" --format json | jq -r '.id')"
SECRET_ID="$(yc lockbox secret get --name "$SECRET_NAME" --format json | jq -r '.id')"
[ -n "$SA_ID" ] && [ "$SA_ID" != "null" ] || { echo "service account not found" >&2; exit 1; }
[ -n "$SECRET_ID" ] && [ "$SECRET_ID" != "null" ] || { echo "Lockbox secret not found" >&2; exit 1; }

if ! yc serverless function get --name "$FUNCTION_NAME" >/dev/null 2>&1; then
  yc serverless function create \
    --name "$FUNCTION_NAME" \
    --description "External LeadGuard readiness watchdog with Telegram alerting"
fi

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
zip -q -j "$workdir/function.zip" handler.py

yc serverless function version create \
  --function-name "$FUNCTION_NAME" \
  --runtime python312 \
  --entrypoint handler.handler \
  --memory 128MB \
  --execution-timeout 30s \
  --service-account-id "$SA_ID" \
  --source-path "$workdir/function.zip" \
  --description "External readiness watchdog with Telegram alerting" \
  --environment "TARGET_URL=$TARGET_URL" \
  --environment "CHECK_TIMEOUT_SECONDS=10" \
  --environment "WATCHDOG_ENVIRONMENT=$WATCHDOG_ENVIRONMENT" \
  --secret "id=$SECRET_ID,key=TELEGRAM_BOT_TOKEN,environment-variable=TELEGRAM_BOT_TOKEN" \
  --secret "id=$SECRET_ID,key=TELEGRAM_CHAT_ID,environment-variable=TELEGRAM_CHAT_ID" \
  --secret "id=$SECRET_ID,key=TELEGRAM_API_IP,environment-variable=TELEGRAM_API_IP" \
  --format json | jq -r '{id, function_id, status, tags}'

if ! yc serverless function list-access-bindings --name "$FUNCTION_NAME" --format json \
  | jq -e --arg id "$SA_ID" \
      '.[] | select(.role_id == "functions.functionInvoker" and .subject.id == $id)' >/dev/null; then
  yc serverless function add-access-binding \
    --name "$FUNCTION_NAME" \
    --role functions.functionInvoker \
    --subject "serviceAccount:$SA_ID"
fi

if ! yc serverless trigger get --name "$TRIGGER_NAME" >/dev/null 2>&1; then
  yc serverless trigger create timer "$TRIGGER_NAME" \
    --description "Check the public LeadGuard stand every five minutes" \
    --cron-expression "0/5 * * * ? *" \
    --invoke-function-name "$FUNCTION_NAME" \
    --invoke-function-service-account-id "$SA_ID"
fi

yc serverless trigger get --name "$TRIGGER_NAME" --format json \
  | jq -r '{id, name, status: (.status // "ACTIVE")}'