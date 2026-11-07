#!/usr/bin/env bash
# Deploy the platform to the GKE Autopilot cluster created by deploy/terraform/gcp.
# REQUIRES AUTHORIZATION: run only with credentials for the target project and an approved
# budget (docs/operations/COSTS.md). Never run by CI on pull requests. Never run so far.
#
#   scripts/cloud/deploy-gke.sh build              # operator: build and push the service and model
#                                                  # images from this checkout, then deploy them
#   scripts/cloud/deploy-gke.sh promote IMAGE@DIGEST
#                                                  # pipeline (.github/workflows/deploy.yml): copy a
#                                                  # released image, unchanged, into Artifact
#                                                  # Registry and deploy it by digest; the model
#                                                  # image stays the one already deployed
#   BOOTSTRAP=1 scripts/cloud/deploy-gke.sh build  # owner, with an admin identity, once and after
#                                                  # any change to a cluster-scoped object
#
# Cluster-scoped objects (Namespace, ClusterRoles and their bindings, PriorityClass) are applied
# only with BOOTSTRAP=1: the deploy workflow's identity (roles/container.developer) cannot change
# RBAC, and a routine deploy refuses to run if those objects differ from the cluster's (review 09,
# R4). If a rollout does not become ready, every deployment and the monitor are rolled back.
#
# Registry, cluster and the backup identity come from `terraform output` unless REGISTRY,
# CLUSTER, LOCATION and BACKUP_SA are set (the deploy workflow sets them from its environment).
set -euo pipefail
cd "$(dirname "$0")/../.."
mode=${1:?usage: deploy-gke.sh build | promote IMAGE@DIGEST}
TF=deploy/terraform/gcp
tf() { terraform -chdir="$TF" output -raw "$1"; }
REGISTRY=${REGISTRY:-$(tf image_repository)}
BACKUP_SA=${BACKUP_SA:-$(tf backup_service_account)}
CLUSTER=${CLUSTER:-$(tf cluster_name)}
LOCATION=${LOCATION:-$(tf cluster_location)}

gcloud auth configure-docker "${REGISTRY%%/*}" --quiet
if [ -z "${KUBECONFIG_READY:-}" ]; then
  gcloud container clusters get-credentials "$CLUSTER" --location "$LOCATION"
fi

case "$mode" in
  build)
    MODEL_DIR=${MODEL_DIR:?set MODEL_DIR to the directory holding the gguf model}
    MODEL_FILE=${MODEL_FILE:-smollm2-360m-instruct-q8_0.gguf}
    TAG=$(git rev-parse --short=12 HEAD)
    docker build -f deploy/docker/Dockerfile -t "$REGISTRY/sit:$TAG" .
    docker build -f deploy/docker/Dockerfile.model --build-arg "MODEL_FILE=$MODEL_FILE" \
      -t "$REGISTRY/sit-model:$TAG" "$MODEL_DIR"
    docker push "$REGISTRY/sit:$TAG"
    docker push "$REGISTRY/sit-model:$TAG"
    SIT_IMAGE=$(docker inspect --format '{{index .RepoDigests 0}}' "$REGISTRY/sit:$TAG")
    MODEL_IMAGE=$(docker inspect --format '{{index .RepoDigests 0}}' "$REGISTRY/sit-model:$TAG")
    ;;
  promote)
    src=${2:?usage: deploy-gke.sh promote IMAGE@DIGEST}
    [[ "$src" =~ @sha256:[0-9a-f]{64}$ ]] || { echo "promote needs an image by digest" >&2; exit 1; }
    digest=${src##*@}
    # a manifest copy: the digest in Artifact Registry is the released one
    docker buildx imagetools create --tag "$REGISTRY/sit:promoted-${digest:7:12}" "$src"
    SIT_IMAGE="$REGISTRY/sit@$digest"
    MODEL_IMAGE=${MODEL_IMAGE:-$(kubectl -n sit get deployment llm-stable \
      -o jsonpath='{.spec.template.spec.initContainers[0].image}')}
    ;;
  *) echo "unknown mode $mode" >&2; exit 2 ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r deploy "$work/"
ov="$work/deploy/k8s/overlays/gke"
# secrets: keep the cluster's (a new token would cut the gateways off the monitor)
if ! kubectl -n sit get secret -o name 2>/dev/null | grep -q sit-secrets; then
  scripts/local/make-secrets.sh "$ov/.secrets" >/dev/null
else
  mkdir -p "$ov/.secrets"
  current=$(kubectl -n sit get secret -o name | grep sit-secrets | tail -1)
  for k in ingest-token operator-token webhook-token checkpoint-key gateway-admin-token grafana-admin-password; do
    v=$(kubectl -n sit get "$current" -o "jsonpath={.data.$k}")
    if [ -n "$v" ]; then printf '%s' "$v" | base64 -d > "$ov/.secrets/$k"; fi
  done
  scripts/local/make-secrets.sh "$ov/.secrets" >/dev/null  # creates any key the cluster lacks
fi
(cd "$ov" && kustomize edit set image "sit=$SIT_IMAGE" "sit-model=$MODEL_IMAGE")
sed -i "s#BACKUP_SERVICE_ACCOUNT#$BACKUP_SA#" "$ov/kustomization.yaml"
kubectl kustomize --load-restrictor LoadRestrictionsNone "$ov" > "$work/manifests.yaml"
python3 scripts/ci/check_manifests.py --namespace sit "$work/manifests.yaml"
python3 - "$work/manifests.yaml" "$work/cluster.yaml" "$work/namespaced.yaml" <<'PY'
import sys, yaml
docs = [d for d in yaml.safe_load_all(open(sys.argv[1])) if d]
scoped = {"Namespace", "ClusterRole", "ClusterRoleBinding", "PriorityClass",
          "CustomResourceDefinition"}
cluster = [d for d in docs if d["kind"] in scoped]
yaml.safe_dump_all(cluster, open(sys.argv[2], "w"))
yaml.safe_dump_all([d for d in docs if d["kind"] not in scoped], open(sys.argv[3], "w"))
PY
if [ -n "${BOOTSTRAP:-}" ]; then
  kubectl apply --server-side -f "$work/cluster.yaml"
else
  # read-only comparison (a server-side dry run would need the write permission it checks)
  python3 - "$work/cluster.yaml" <<'PY'
import json, subprocess, sys, yaml
KEYS = {"ClusterRole": ("rules",), "ClusterRoleBinding": ("roleRef", "subjects"),
        "PriorityClass": ("value", "globalDefault", "preemptionPolicy"), "Namespace": ()}
bad = []
for d in yaml.safe_load_all(open(sys.argv[1])):
    if not d:
        continue
    kind, name = d["kind"], d["metadata"]["name"]
    r = subprocess.run(["kubectl", "get", kind, name, "-o", "json"], capture_output=True, text=True)
    if r.returncode != 0:
        bad.append(f"{kind}/{name}: missing or unreadable")
        continue
    live = json.loads(r.stdout)
    for k in KEYS.get(kind, ()):
        if live.get(k) != d.get(k):
            bad.append(f"{kind}/{name}: {k} differs")
if bad:
    sys.exit("cluster-scoped objects differ from the cluster's (the owner runs BOOTSTRAP=1 "
             "first):\n  " + "\n  ".join(bad))
PY
fi
# without --force-conflicts: a field another manager owns (an autoscaler's replicas, an engaged
# kill switch) makes the apply fail instead of being overwritten
kubectl apply --server-side -f "$work/namespaced.yaml"
rolled_back() {
  echo "a rollout did not become ready: rolling everything back" >&2
  for r in deployment/gateway deployment/llm-stable deployment/llm-canary statefulset/monitor; do
    kubectl -n sit rollout undo "$r" || true
  done
  exit 1
}
for r in statefulset/monitor deployment/gateway deployment/llm-stable deployment/llm-canary; do
  kubectl -n sit rollout status "$r" --timeout=900s || rolled_back
done
echo "deployed $SIT_IMAGE"
