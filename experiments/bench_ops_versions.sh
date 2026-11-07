#!/usr/bin/env bash
# Compare the engine's cost across versions of the library with the same benchmark harness
# (experiments/bench_ops.py), interleaved (A B C, A B C, ...) so slow drift of the machine does
# not favour one version. Run on an otherwise idle machine (the local cluster paused).
#
#   experiments/bench_ops_versions.sh REPS SCALES LABEL=REF [LABEL=REF ...]
#   experiments/bench_ops_versions.sh 3 1,100,1000 c84fe8a=c84fe8a a883388=a883388 head=WORKTREE
#
# REF is a commit (its src/ is exported with git archive) or WORKTREE (the working tree's src/).
# Output: results/bench-ops/versions/<LABEL>/rep<k>/{engine_scaling,checkpoints,meta}.json
set -euo pipefail
cd "$(dirname "$0")/.."
reps=$1 scales=$2
shift 2
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
declare -a labels=() paths=()
for spec in "$@"; do
  label=${spec%%=*} ref=${spec#*=}
  if [ "$ref" = WORKTREE ]; then
    paths+=("$PWD/src")
  else
    mkdir -p "$tmp/$label"
    git archive "$ref" src | tar -x -C "$tmp/$label"
    paths+=("$tmp/$label/src")
  fi
  labels+=("$label")
done
for k in $(seq 1 "$reps"); do
  for i in "${!labels[@]}"; do
    out=results/bench-ops/versions/${labels[$i]}/rep$k
    mkdir -p "$out"
    echo "[bench] rep $k ${labels[$i]} -> $out" >&2
    PYTHONPATH=${paths[$i]} python3 -m experiments.bench_ops --only engine,checkpoint \
      --scales "$scales" --out "$out" > "$out.log" 2>&1 || { echo "failed: see $out.log" >&2; exit 1; }
  done
done
