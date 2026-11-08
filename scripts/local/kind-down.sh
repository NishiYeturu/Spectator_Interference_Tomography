#!/usr/bin/env bash
# Delete the local cluster (and with it every volume). Secrets in deploy/k8s/overlays/kind/.secrets stay.
set -euo pipefail
kind delete cluster --name "${CLUSTER:-sit}"
