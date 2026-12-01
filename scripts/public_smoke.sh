#!/usr/bin/env bash
# Public contour smoke test: DNS, TLS, redirect, headers and exposure.
#
# Usage:
#   scripts/public_smoke.sh [domain]
#
# It needs no credentials and never sends ingestion traffic. Exit code is
# non-zero when any check fails, so it can gate a release or a demo run.
set -euo pipefail

domain="${1:-leadguard.kotelnikova-ek.ru}"
failures=()

pass() { echo "PASS  $*"; }
fail() { echo "FAIL  $*"; failures+=("$*"); }

check_code() {
    local label="$1" expected="$2" url="$3"
    local code
    code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "$url" || true)"
    if [[ "$code" == "$expected" ]]; then
        pass "$label ($code)"
    else
        fail "$label (expected $expected, got ${code:-no response})"
    fi
}

echo "public smoke test for $domain"

# 1. Public health endpoint over HTTPS.
check_code "https health/live" 200 "https://$domain/health/live"

# 2. Plain HTTP redirects to HTTPS.
code="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 10 "http://$domain/health/live" || true)"
location="$(curl -sSI --max-time 10 "http://$domain/health/live" | tr -d '\r' | awk 'tolower($1)=="location:"{print $2}' || true)"
if [[ "$code" == "301" && "$location" == https://* ]]; then
    pass "http redirects to https ($location)"
else
    fail "http redirect (code ${code:-none}, location ${location:-none})"
fi

# 3. HSTS and baseline security headers on the HTTPS response.
headers="$(curl -sSI --max-time 10 "https://$domain/health/live" | tr -d '\r' || true)"
for header in "strict-transport-security" "x-content-type-options" "x-frame-options" "content-security-policy"; do
    if grep -qi "^$header:" <<<"$headers"; then
        pass "header $header"
    else
        fail "header $header missing"
    fi
done

# 4. Metrics must not be reachable publicly.
check_code "https /metrics is hidden" 404 "https://$domain/metrics"

# 5. Certificate covers the domain.
cert="$(echo | openssl s_client -connect "$domain:443" -servername "$domain" 2>/dev/null || true)"
if grep -q "subject=.*CN *= *$domain" <<<"$cert"; then
    pass "certificate CN matches $domain"
else
    fail "certificate CN does not match $domain"
fi
if grep -q "Verify return code: 0 (ok)" <<<"$cert"; then
    pass "certificate chain verifies"
else
    fail "certificate chain verification failed"
fi

# 6. Only modern TLS versions are accepted.
for version in tls1_2 tls1_3; do
    if echo | openssl s_client -connect "$domain:443" -servername "$domain" "-$version" >/dev/null 2>&1; then
        pass "TLS $version accepted"
    else
        fail "TLS $version rejected"
    fi
done
if echo | openssl s_client -connect "$domain:443" -servername "$domain" -tls1_1 >/dev/null 2>&1; then
    fail "TLS 1.1 still accepted"
else
    pass "TLS 1.1 refused"
fi

echo
if ((${#failures[@]})); then
    echo "PUBLIC SMOKE TEST FAILED: ${failures[*]}" >&2
    exit 1
fi
echo "PUBLIC SMOKE TEST PASSED"