#!/usr/bin/env bash
# Install and configure loopback-only Prometheus monitoring on the LeadGuard VM.
#
# Installs the distribution packages (Prometheus, node_exporter,
# blackbox_exporter), renders the repository configuration with the real
# metrics token, loads the alert rules and restarts the services.
#
# Ubuntu packages listen on all interfaces by default; the ARGS files below pin
# every listener to 127.0.0.1. Alertmanager is not installed: the separate
# leadguard-alerts service polls the Prometheus API and sends firing/recovery
# transitions to Telegram.
#
# Usage (as root on the VM):
#   sudo infrastructure/monitoring/install.sh
#
# Environment:
#   ENV_FILE=/etc/leadguard/leadguard.env
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo_root="$(cd "$here/../.." && pwd)"
env_file="${ENV_FILE:-/etc/leadguard/leadguard.env}"

if [[ $EUID -ne 0 ]]; then
  echo "install.sh must run as root" >&2
  exit 2
fi
if [[ ! -r "$env_file" ]]; then
  echo "cannot read $env_file" >&2
  exit 1
fi

metrics_token="$(sed -n 's/^METRICS_TOKEN=//p' "$env_file" | tail -n 1)"
if [[ -z "$metrics_token" ]]; then
  echo "METRICS_TOKEN is not set in $env_file" >&2
  exit 1
fi

export DEBIAN_FRONTEND=noninteractive
apt-get install -y --quiet prometheus prometheus-node-exporter prometheus-blackbox-exporter

# Render loopback listeners. The packaged units execute "$ARGS".
cat > /etc/default/prometheus <<'EOF'
ARGS="--config.file=/etc/prometheus/prometheus.yml --storage.tsdb.path=/var/lib/prometheus --storage.tsdb.retention.time=15d --web.listen-address=127.0.0.1:9090"
EOF
cat > /etc/default/prometheus-node-exporter <<'EOF'
ARGS="--web.listen-address=127.0.0.1:9100"
EOF
cat > /etc/default/prometheus-blackbox-exporter <<'EOF'
ARGS="--config.file=/etc/prometheus/blackbox.yml --web.listen-address=127.0.0.1:9115"
EOF

render="$(mktemp)"
trap 'rm -f "$render"' EXIT
sed "s|REPLACE_WITH_METRICS_TOKEN|${metrics_token}|g" \
  "$repo_root/monitoring/prometheus.yml" > "$render"
install -o root -g prometheus -m 0640 "$render" /etc/prometheus/prometheus.yml
install -o root -g prometheus -m 0644 \
  "$repo_root/monitoring/alerts/leadguard.rules.yml" /etc/prometheus/leadguard.rules.yml

promtool check config /etc/prometheus/prometheus.yml

systemctl daemon-reload
systemctl enable --now prometheus prometheus-node-exporter prometheus-blackbox-exporter
systemctl restart prometheus prometheus-node-exporter prometheus-blackbox-exporter

for _ in $(seq 1 30); do
  if curl --fail --silent --output /dev/null http://127.0.0.1:9090/-/ready; then
    break
  fi
  sleep 1
done

echo "prometheus: $(curl --fail --silent http://127.0.0.1:9090/-/ready)"
echo "listeners:"
ss -lntp | grep -E ':(9090|9100|9115)\b' || true