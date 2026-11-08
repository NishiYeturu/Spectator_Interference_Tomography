#!/usr/bin/env bash
# The Prometheus rules, the Alertmanager configuration and the Grafana dashboards are generated
# from deploy/config (src/sit/ops/promgen.py). Regenerate them and fail if the committed copies
# differ: a hand edit, or a change to the SLOs without regenerating.
set -euo pipefail
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
sit gen prometheus-rules --out "$tmp/sit-rules.yaml" >/dev/null
sit gen alertmanager --webhook-url http://monitor:8080/v1/alertmanager --out "$tmp/alertmanager.yml" >/dev/null
sit gen dashboards --out "$tmp/dashboards" >/dev/null
status=0
diff -u deploy/prometheus/rules/sit-rules.yaml "$tmp/sit-rules.yaml" || status=1
diff -u deploy/alertmanager/alertmanager.yml "$tmp/alertmanager.yml" || status=1
diff -ru deploy/grafana/dashboards "$tmp/dashboards" || status=1
[ $status -eq 0 ] && echo "generated files are up to date" || echo "regenerate with: sit gen ..." >&2
exit $status
