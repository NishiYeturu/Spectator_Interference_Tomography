#!/usr/bin/env bash
# promtool (rule syntax and the rule unit tests) and amtool (Alertmanager configuration), run
# from the digest-pinned images the platform deploys (deploy/k8s/images.lock).
set -euo pipefail
cd "$(dirname "$0")/../.."
prom=prom/prometheus@$(awk '$1 == "prom/prometheus:v3.5.0" {print $2}' deploy/k8s/images.lock)
am=prom/alertmanager@$(awk '$1 == "prom/alertmanager:v0.28.1" {print $2}' deploy/k8s/images.lock)
docker run --rm -v "$PWD/deploy/prometheus:/w:ro" --entrypoint promtool "$prom" check rules /w/rules/sit-rules.yaml
docker run --rm -v "$PWD/deploy/prometheus:/w:ro" -w /w/tests --entrypoint promtool "$prom" test rules sit-rules.test.yaml
docker run --rm -v "$PWD/deploy/alertmanager:/w:ro" --entrypoint amtool "$am" check-config /w/alertmanager.yml
