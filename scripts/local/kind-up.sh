#!/usr/bin/env bash
# Bring up the SIT platform on a local kind cluster, from images built or verified on this host.
#   MODEL_DIR=/path/to/models scripts/local/kind-up.sh
# Steps: host check, cluster, images (third-party ones verified against deploy/k8s/images.lock),
# secrets, metrics-server, the kind overlay, rollout waits. Idempotent: re-running updates.
set -euo pipefail
cd "$(dirname "$0")/../.."
CLUSTER=${CLUSTER:-sit}
MODEL_DIR=${MODEL_DIR:?set MODEL_DIR to the directory holding the gguf model}
MODEL_FILE=${MODEL_FILE:-smollm2-360m-instruct-q8_0.gguf}
CTX="kind-$CLUSTER"
log() { printf '[kind-up %s] %s\n' "$(date -u +%H:%M:%S)" "$*"; }

# cgroup v1 hosts: kubelet expects every controller the kernel lists to be mounted.
if [ -f /sys/fs/cgroup/cpu/cpu.shares ] || [ -d /sys/fs/cgroup/cpu ]; then
  for c in hugetlb perf_event; do
    if grep -q "^$c" /proc/cgroups && ! mountpoint -q "/sys/fs/cgroup/$c" 2>/dev/null; then
      log "mounting the $c cgroup controller (cgroup v1 host)"
      mkdir -p "/sys/fs/cgroup/$c" && mount -t cgroup -o "$c" cgroup "/sys/fs/cgroup/$c"
    fi
  done
fi

if ! kind get clusters 2>/dev/null | grep -qx "$CLUSTER"; then
  log "creating cluster $CLUSTER"
  kind create cluster --config deploy/kind/cluster.yaml --wait 240s
fi

# A single node gains nothing from two CoreDNS replicas, and their CPU request is needed.
kubectl --context "$CTX" -n kube-system scale deployment coredns --replicas=1 >/dev/null

PLATFORM=${PLATFORM:-linux/$(docker version --format '{{.Server.Arch}}')}
full_ref() {  # the name containerd gives an image reference
  local r=$1 first=${1%%/*}
  if [[ "$r" != */* ]]; then echo "docker.io/library/$r"
  elif [[ "$first" == *.* || "$first" == *:* || "$first" == localhost ]]; then echo "$r"
  else echo "docker.io/$r"; fi
}
in_nodes() {  # the image is present in every node of the cluster
  local node
  for node in $(kind get nodes --name "$CLUSTER"); do
    docker exec "$node" crictl inspecti -q "$(full_ref "$1")" >/dev/null 2>&1 || return 1
  done
}

# Images already in the nodes are not needed on the host (a small disk can then drop the host
# copies); third-party ones were checked against images.lock before they were first loaded.
log "building images"
docker image inspect sit:dev >/dev/null 2>&1 || docker build -f deploy/docker/Dockerfile -t sit:dev .
if ! docker image inspect "sit-model:smollm2-360m-q8" >/dev/null 2>&1 &&
   ! in_nodes sit-model:smollm2-360m-q8; then
  docker build -f deploy/docker/Dockerfile.model --build-arg "MODEL_FILE=$MODEL_FILE" \
    -t sit-model:smollm2-360m-q8 "$MODEL_DIR"
fi

log "verifying third-party images against deploy/k8s/images.lock"
grep -v '^#' deploy/k8s/images.lock | while read -r ref digest; do
  [ -z "$ref" ] && continue
  if ! docker image inspect "$ref" >/dev/null 2>&1 && in_nodes "$ref"; then continue; fi
  repo="${ref%:*}"
  docker image inspect "$ref" >/dev/null 2>&1 || docker pull "$repo@$digest" >/dev/null
  docker image inspect "$ref" >/dev/null 2>&1 || docker tag "$repo@$digest" "$ref"
  got=$(docker image inspect "$ref" --format '{{range .RepoDigests}}{{println .}}{{end}}' | grep -c "$digest" || true)
  if [ "$got" -lt 1 ]; then echo "image $ref does not match $digest" >&2; exit 1; fi
done

# `kind load docker-image` imports with --all-platforms, which fails on Docker's containerd image
# store: a pulled image keeps its multi-platform index but only this platform's layers. So save
# one platform and import that. A stamp in the node records the image ID last loaded, so
# re-running only reloads images that changed.
CHANGED=()
load_image() {
  local img=$1 id node stamp
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    in_nodes "$img" && return 0
    echo "image $img is neither on the host nor in the nodes" >&2; return 1
  fi
  id=$(docker image inspect --format '{{.Id}}' "$img")
  stamp="/var/lib/sit-loaded/$(printf '%s' "$img" | tr '/:@' '___')"
  for node in $(kind get nodes --name "$CLUSTER"); do
    if [ "$(docker exec "$node" cat "$stamp" 2>/dev/null || true)" = "$id" ] &&
       docker exec "$node" crictl inspecti -q "$(full_ref "$img")" >/dev/null 2>&1; then
      continue
    fi
    log "  $img -> $node"
    docker save --platform "$PLATFORM" "$img" \
      | docker exec -i "$node" ctr --namespace=k8s.io images import --digests \
          --snapshotter=overlayfs --platform "$PLATFORM" - >/dev/null
    docker exec "$node" sh -c "mkdir -p /var/lib/sit-loaded && printf '%s' '$id' > '$stamp'"
    CHANGED+=("$img")
  done
}
log "loading images into the node ($PLATFORM)"
for img in sit:dev sit-model:smollm2-360m-q8 $(grep -v '^#' deploy/k8s/images.lock | awk '{print $1}' | grep -v busybox); do
  load_image "$img"
done

log "secrets"
scripts/local/make-secrets.sh deploy/k8s/overlays/kind/.secrets >/dev/null

log "metrics-server and the platform"
kubectl --context "$CTX" apply --server-side --force-conflicts -f deploy/k8s/cluster-addons/metrics-server.yaml >/dev/null
# Only on hosts where kindnet cannot enforce NetworkPolicies (see the add-on's header).
if [ "${KIND_NETPOL:-kindnet}" = "kube-router" ]; then
  kubectl --context "$CTX" apply --server-side --force-conflicts -f deploy/k8s/cluster-addons/kube-router-netpol.yaml >/dev/null
fi
kubectl --context "$CTX" kustomize --load-restrictor LoadRestrictionsNone deploy/k8s/overlays/kind \
  | kubectl --context "$CTX" apply --server-side --force-conflicts -f - >/dev/null

# The overlay names images by tag, so a rebuilt sit:dev does not change any pod template; restart
# the workloads that run it so they pick it up.
if [[ " ${CHANGED[*]} " == *" sit:dev "* ]]; then
  log "sit:dev changed: restarting the workloads that run it"
  kubectl --context "$CTX" -n sit rollout restart statefulset/monitor deployment/gateway >/dev/null
  kubectl --context "$CTX" -n sit get deployment loadgen >/dev/null 2>&1 &&
    kubectl --context "$CTX" -n sit rollout restart deployment/loadgen >/dev/null
fi

log "waiting for rollouts"
for r in statefulset/monitor deployment/gateway deployment/llm-stable deployment/llm-canary \
         statefulset/prometheus deployment/alertmanager deployment/grafana deployment/kube-state-metrics; do
  kubectl --context "$CTX" -n sit rollout status "$r" --timeout=600s
done
log "up. Port-forward with: scripts/local/kind-forward.sh"
