#!/usr/bin/env bash
# Check that the NetworkPolicies are enforced on the running cluster: an unlabelled pod in the
# namespace may reach the gateway (clients) but not the monitor, the model servers, Prometheus or
# Alertmanager; the gateway may reach the monitor and the model servers. Prints one line per
# probe and exits 1 if any result differs from the policy.
set -uo pipefail
CTX="kind-${CLUSTER:-sit}"
K="kubectl --context $CTX -n sit"
overrides='{"spec":{"automountServiceAccountToken":false,"securityContext":{"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}},"containers":[{"name":"probe","image":"sit:dev","imagePullPolicy":"IfNotPresent","command":["sleep","300"],"securityContext":{"allowPrivilegeEscalation":false,"readOnlyRootFilesystem":true,"capabilities":{"drop":["ALL"]}}}]}}'
$K delete pod netpol-probe --ignore-not-found --wait=true >/dev/null 2>&1
$K run netpol-probe --image=sit:dev --restart=Never --overrides="$overrides" >/dev/null
$K wait --for=condition=Ready pod/netpol-probe --timeout=120s >/dev/null
probe() {  # pod url expected(open|blocked)
  local pod=$1 url=$2 want=$3 got
  if $K exec "$pod" -- python -c "import sys,urllib.request
try:
    urllib.request.urlopen(sys.argv[1], timeout=4)
except urllib.error.HTTPError:
    pass" "$url" >/dev/null 2>&1; then got=open; else got=blocked; fi
  printf '%-8s %-14s -> %-38s %s\n' "$([ "$got" = "$want" ] && echo PASS || echo FAIL)" "$pod" "$url" "$got"
  [ "$got" = "$want" ]
}
fail=0
gw=$($K get pods -l app.kubernetes.io/name=gateway -o jsonpath='{.items[0].metadata.name}')
probe netpol-probe http://gateway:8000/healthz open || fail=1
probe netpol-probe http://monitor:8080/healthz blocked || fail=1
probe netpol-probe http://llm-stable:8080/health blocked || fail=1
probe netpol-probe http://prometheus:9090/-/healthy blocked || fail=1
probe netpol-probe http://alertmanager:9093/-/healthy blocked || fail=1
probe "$gw" http://monitor:8080/healthz open || fail=1
probe "$gw" http://llm-canary:8080/health open || fail=1
probe "$gw" http://prometheus:9090/-/healthy blocked || fail=1
$K delete pod netpol-probe --wait=false >/dev/null
exit $fail
