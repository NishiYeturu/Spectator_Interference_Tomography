#!/usr/bin/env bash
# Forward the platform's services to localhost (gateway 18000, monitor 18080, Prometheus 19090,
# Alertmanager 19093, Grafana 13000). Ctrl-C stops them.
set -euo pipefail
CTX="kind-${CLUSTER:-sit}"
pids=()
for pair in gateway:18000:8000 monitor:18080:8080 prometheus:19090:9090 alertmanager:19093:9093 grafana:13000:3000; do
  IFS=: read -r svc local remote <<<"$pair"
  kubectl --context "$CTX" -n sit port-forward "svc/$svc" "$local:$remote" >/dev/null 2>&1 &
  pids+=($!)
done
trap 'kill "${pids[@]}" 2>/dev/null' EXIT
echo "forwarding: gateway :18000, monitor :18080, prometheus :19090, alertmanager :19093, grafana :13000"
wait
