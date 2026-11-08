#!/usr/bin/env bash
# Render both overlays (with throwaway secrets: the real ones are never in the repository) and
# check them: schemas (kubeconform -strict) and cross-references (check_manifests.py). Also the
# cluster add-ons and the test fixtures.
set -euo pipefail
cd "$(dirname "$0")/../.."
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
for overlay in kind gke; do
  dir=deploy/k8s/overlays/$overlay
  created=""
  if [ ! -d "$dir/.secrets" ]; then
    scripts/local/make-secrets.sh "$dir/.secrets" >/dev/null
    created=yes
  fi
  kubectl kustomize --load-restrictor LoadRestrictionsNone "$dir" > "$tmp/$overlay.yaml"
  if [ -n "$created" ]; then rm -rf "$dir/.secrets"; fi
  kubeconform -strict -summary "$tmp/$overlay.yaml"
  python3 scripts/ci/check_manifests.py --namespace sit "$tmp/$overlay.yaml"
done
kubeconform -strict -summary deploy/k8s/cluster-addons/*.yaml deploy/k8s/testing/*.yaml
