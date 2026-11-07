"""Cross-reference checks on rendered Kubernetes manifests (what schema validation cannot see).

    kubectl kustomize --load-restrictor LoadRestrictionsNone deploy/k8s/overlays/kind \\
      | python3 scripts/ci/check_manifests.py --namespace sit

Checks: every namespaced object is in the expected namespace; every Secret, ConfigMap,
ServiceAccount and PersistentVolumeClaim a pod template refers to exists in the render (or is
created by a StatefulSet volume claim template); every Service, PodDisruptionBudget and
NetworkPolicy selector matches at least one pod template; every HorizontalPodAutoscaler targets a
workload in the render; every RoleBinding names a Role and ServiceAccounts in the render;
every llama.cpp container bounds its prompt cache (`--cache-ram`, AUDIT_V3 I11).
(Written after an overlay's generated Secret landed in the "default" namespace while its pods,
in "sit", kept pointing at the unhashed name: schema validation passed, the pods could not
start.) Exit status 1 with one line per problem.
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Iterator
from typing import Any

import yaml

CLUSTER_SCOPED = {"Namespace", "ClusterRole", "ClusterRoleBinding", "PriorityClass",
                  "StorageClass", "CustomResourceDefinition", "APIService",
                  "ValidatingWebhookConfiguration", "MutatingWebhookConfiguration",
                  "PersistentVolume"}  # fmt: skip
WORKLOADS = {"Deployment", "StatefulSet", "DaemonSet", "Job", "ReplicaSet"}


def pod_templates(objs: list[dict[str, Any]]) -> Iterator[tuple[dict[str, Any], dict[str, Any]]]:
    for o in objs:
        if o["kind"] in WORKLOADS:
            yield o, o["spec"]["template"]
        elif o["kind"] == "CronJob":
            yield o, o["spec"]["jobTemplate"]["spec"]["template"]
        elif o["kind"] == "Pod":
            yield o, o


def matches(selector: dict[str, Any] | None, labels: dict[str, str]) -> bool:
    if selector is None:
        return False
    for k, v in (selector.get("matchLabels") or {}).items():
        if labels.get(k) != v:
            return False
    for e in selector.get("matchExpressions") or []:
        key, op, vals = e["key"], e["operator"], e.get("values") or []
        if op == "In" and labels.get(key) not in vals:
            return False
        if op == "NotIn" and labels.get(key) in vals:
            return False
        if op == "Exists" and key not in labels:
            return False
        if op == "DoesNotExist" and key in labels:
            return False
    return True


def check(objs: list[dict[str, Any]], namespace: str) -> list[str]:
    problems: list[str] = []
    have: dict[tuple[str, str], dict[str, Any]] = {}
    for o in objs:
        name = f"{o['kind']}/{o['metadata']['name']}"
        if o["kind"] not in CLUSTER_SCOPED:
            ns = o["metadata"].get("namespace")
            if ns != namespace:
                problems.append(f"{name}: namespace {ns!r}, expected {namespace!r}")
        have[(o["kind"], o["metadata"]["name"])] = o

    def need(kind: str, ref: str, who: str, what: str) -> None:
        if (kind, ref) not in have:
            problems.append(f"{who}: {what} refers to {kind} {ref!r}, not in the manifests")

    templates = list(pod_templates(objs))
    for owner, tpl in templates:
        who = f"{owner['kind']}/{owner['metadata']['name']}"
        spec = tpl["spec"]
        claims = {
            c["metadata"]["name"] for c in owner.get("spec", {}).get("volumeClaimTemplates", [])
        }
        sa = spec.get("serviceAccountName")
        if sa and sa != "default":
            need("ServiceAccount", sa, who, "serviceAccountName")
        for v in spec.get("volumes") or []:
            if "secret" in v:
                need("Secret", v["secret"]["secretName"], who, f"volume {v['name']}")
            if "configMap" in v:
                need("ConfigMap", v["configMap"]["name"], who, f"volume {v['name']}")
            if "persistentVolumeClaim" in v:
                cn = v["persistentVolumeClaim"]["claimName"]
                if cn not in claims:
                    need("PersistentVolumeClaim", cn, who, f"volume {v['name']}")
            for src in (v.get("projected") or {}).get("sources") or []:
                if "secret" in src:
                    need("Secret", src["secret"]["name"], who, f"projected volume {v['name']}")
                if "configMap" in src:
                    need(
                        "ConfigMap", src["configMap"]["name"], who, f"projected volume {v['name']}"
                    )
        volumes = {v["name"] for v in spec.get("volumes") or []} | claims
        for c in (spec.get("initContainers") or []) + spec["containers"]:
            for m in c.get("volumeMounts") or []:
                if m["name"] not in volumes:
                    problems.append(
                        f"{who}: container {c['name']} mounts undefined volume {m['name']!r}"
                    )
            for e in c.get("env") or []:
                vf = e.get("valueFrom") or {}
                if "secretKeyRef" in vf and not vf["secretKeyRef"].get("optional"):
                    need("Secret", vf["secretKeyRef"]["name"], who, f"env {e['name']}")
                if "configMapKeyRef" in vf and not vf["configMapKeyRef"].get("optional"):
                    need("ConfigMap", vf["configMapKeyRef"]["name"], who, f"env {e['name']}")
            for ef in c.get("envFrom") or []:
                if "secretRef" in ef:
                    need("Secret", ef["secretRef"]["name"], who, "envFrom")
                if "configMapRef" in ef:
                    need("ConfigMap", ef["configMapRef"]["name"], who, "envFrom")
        # Secret files are owned by root; a non-root process can read a file without the
        # "other" read bit only through fsGroup (the gateway once crash-looped on this).
        psc = spec.get("securityContext") or {}
        for v in spec.get("volumes") or []:
            src = v.get("secret") or v.get("configMap")
            if src is None:
                continue
            mode = src.get("defaultMode", 0o644)
            readers = [
                c["name"]
                for c in (spec.get("initContainers") or []) + spec["containers"]
                if any(m["name"] == v["name"] for m in c.get("volumeMounts") or [])
            ]
            for cname in readers:
                c = next(
                    x
                    for x in (spec.get("initContainers") or []) + spec["containers"]
                    if x["name"] == cname
                )
                uid = (c.get("securityContext") or {}).get("runAsUser", psc.get("runAsUser"))
                if not mode & 0o004 and uid not in (None, 0) and "fsGroup" not in psc:
                    problems.append(
                        f"{who}: volume {v['name']} (mode {mode:o}) is unreadable by "
                        f"container {cname} (uid {uid}) without fsGroup"
                    )
        pc = spec.get("priorityClassName")
        if pc and not pc.startswith("system-"):
            need("PriorityClass", pc, who, "priorityClassName")

    labels = [(o, t.get("metadata", {}).get("labels") or {}) for o, t in templates]
    for o in objs:
        who = f"{o['kind']}/{o['metadata']['name']}"
        if o["kind"] == "Service" and o["spec"].get("selector"):
            sel = {"matchLabels": o["spec"]["selector"]}
            if not any(matches(sel, lab) for _, lab in labels):
                problems.append(f"{who}: selector {o['spec']['selector']} matches no pod template")
        if o["kind"] == "PodDisruptionBudget" and not any(
            matches(o["spec"].get("selector"), lab) for _, lab in labels
        ):
            problems.append(f"{who}: selector matches no pod template")
        if o["kind"] == "NetworkPolicy":
            ps = o["spec"].get("podSelector")
            narrowed = ps and (ps.get("matchLabels") or ps.get("matchExpressions"))
            if narrowed and not any(matches(ps, lab) for _, lab in labels):
                problems.append(f"{who}: podSelector matches no pod template")
        if o["kind"] == "HorizontalPodAutoscaler":
            ref = o["spec"]["scaleTargetRef"]
            need(ref["kind"], ref["name"], who, "scaleTargetRef")
        if o["kind"] in WORKLOADS and o["kind"] != "Job":
            sel = o["spec"].get("selector")
            tl = o["spec"]["template"].get("metadata", {}).get("labels") or {}
            if not matches(sel, tl):
                problems.append(f"{who}: selector does not match its own pod template")
        if o["kind"] == "HorizontalPodAutoscaler":
            # an autoscaled workload must not pin replicas: every apply would reset the
            # autoscaler's choice (review 09)
            ref = o["spec"]["scaleTargetRef"]
            for t in objs:
                if (t["kind"] == ref["kind"] and t["metadata"]["name"] == ref["name"]
                        and "replicas" in t.get("spec", {})):  # fmt: skip
                    problems.append(f"{ref['kind']}/{ref['name']}: sets replicas but is "
                                    f"autoscaled by {who}")  # fmt: skip
        if o["kind"] in WORKLOADS or o["kind"] == "CronJob":
            spec = o["spec"]
            tmpl = (
                spec["jobTemplate"]["spec"]["template"]
                if o["kind"] == "CronJob"
                else spec["template"]
            )
            for c in tmpl["spec"].get("containers", []) + tmpl["spec"].get("initContainers", []):
                res = c.get("resources") or {}
                for r, want in (res.get("requests") or {}).items():
                    lim = (res.get("limits") or {}).get(r)
                    if lim is not None and _quantity(want) > _quantity(lim):
                        problems.append(f"{who}: container {c['name']} requests {r} {want} above "
                                        f"its limit {lim} (the API server refuses it)")  # fmt: skip
                # llama.cpp's prompt cache grew into the container's memory limit and the model
                # server was OOM-killed twice (AUDIT_V3 I11): every llama-server must bound it
                args = [str(x) for x in c.get("command", []) + c.get("args", [])]
                llama = any("llama-server" in a for a in args) or (
                    c["name"] == "llm" and any(a.startswith("-m") for a in args)
                )
                if llama and "--cache-ram" not in args:
                    problems.append(f"{who}: container {c['name']} runs llama.cpp without "
                                    "--cache-ram (its prompt cache is unbounded: I11)")  # fmt: skip
        if o["kind"] == "RoleBinding":
            rr = o["roleRef"]
            need(rr["kind"], rr["name"], who, "roleRef")
            for s in o.get("subjects") or []:
                if s["kind"] == "ServiceAccount":
                    need("ServiceAccount", s["name"], who, "subject")
    return problems


_SUFFIX = {"Ki": 2**10, "Mi": 2**20, "Gi": 2**30, "Ti": 2**40, "k": 1e3, "M": 1e6, "G": 1e9,
           "T": 1e12, "m": 1e-3}  # fmt: skip


def _quantity(q: Any) -> float:
    """A Kubernetes resource quantity as a number (CPU in cores, memory in bytes)."""
    s = str(q)
    for suf in sorted(_SUFFIX, key=len, reverse=True):
        if s.endswith(suf):
            return float(s[: -len(suf)]) * _SUFFIX[suf]
    return float(s)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--namespace", required=True)
    ap.add_argument("file", nargs="?", default="-")
    a = ap.parse_args(argv)
    if a.file == "-":
        text = sys.stdin.read()
    else:
        with open(a.file, encoding="utf-8") as f:
            text = f.read()
    objs = [o for o in yaml.safe_load_all(text) if o]
    problems = check(objs, a.namespace)
    for p in problems:
        print(p)
    print(f"{len(objs)} objects, {len(problems)} problems", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
