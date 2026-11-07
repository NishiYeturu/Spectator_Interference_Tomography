#!/usr/bin/env bash
# Deploy the platform to the GKE Autopilot cluster created by deploy/terraform/gcp.
# REQUIRES AUTHORIZATION: run only with credentials for the target project and an approved
# budget (docs/operations/COSTS.md). Never run by CI on pull requests.
#   scripts/cloud/deploy-gke.sh            (from the repository root, after terraform apply)
set -euo pipefail
cd "$(dirname "$0")/../.."
TF=deploy/terraform/gcp
REGISTRY=$(terraform -chdir="$TF" output -raw image_repository)
BACKUP_SA=$(terraform -chdir="$TF" output -raw backup_service_account)
CLUSTER=$(terraform -chdir="$TF" output -raw cluster_name)
LOCATION=$(terraform -chdir="$TF" output -raw cluster_location)
TAG=$(git rev-parse --short=12 HEAD)
MODEL_DIR=${MODEL_DIR:?set MODEL_DIR}
MODEL_FILE=${MODEL_FILE:-smollm2-360m-instruct-q8_0.gguf}

gcloud auth configure-docker "${REGISTRY%%/*}" --quiet
docker build -f deploy/docker/Dockerfile -t "$REGISTRY/sit:$TAG" .
docker build -f deploy/docker/Dockerfile.model --build-arg "MODEL_FILE=$MODEL_FILE" \
  -t "$REGISTRY/sit-model:$TAG" "$MODEL_DIR"
docker push "$REGISTRY/sit:$TAG"
docker push "$REGISTRY/sit-model:$TAG"
SIT_DIGEST=$(docker inspect --format '{{index .RepoDigests 0}}' "$REGISTRY/sit:$TAG")
MODEL_DIGEST=$(docker inspect --format '{{index .RepoDigests 0}}' "$REGISTRY/sit-model:$TAG")

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r deploy "$work/"
ov="$work/deploy/k8s/overlays/gke"
scripts/local/make-secrets.sh "$ov/.secrets" >/dev/null
(cd "$ov" && kustomize edit set image "sit=$SIT_DIGEST" "sit-model=$MODEL_DIGEST")
sed -i "s#BACKUP_SERVICE_ACCOUNT#$BACKUP_SA#" "$ov/kustomization.yaml"

gcloud container clusters get-credentials "$CLUSTER" --location "$LOCATION"
kubectl kustomize --load-restrictor LoadRestrictionsNone "$ov" | kubectl apply --server-side -f -
for r in statefulset/monitor deployment/gateway deployment/llm-stable deployment/llm-canary; do
  kubectl -n sit rollout status "$r" --timeout=900s
done
