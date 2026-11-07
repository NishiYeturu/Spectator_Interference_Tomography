"""The owner's report for the local kind deployment, generated from the platform's own records.

    python3 scripts/ops/ownership_report.py [--since 2026-11-07T04:18:00Z] [--until now]
        [--saved results/operations/kind-2026-11-07/before-e1-reset]

Writes docs/operations/OWNERSHIP_REPORT.md and results/operations/ownership/<until>.json.
Sources: Prometheus (requests, SLO events, error budget, kube-state-metrics), the monitor's
incidents and action audit log (live, plus copies saved before a state reset), and the
Kubernetes objects' revision history. Every number in the report is computed here; the
definitions are printed with it. Nothing is estimated: a number that cannot be computed is
reported as unavailable, with the reason.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts" / "drills"))
import drill as d  # noqa: E402  (kubectl, port-forwards, monitor API)

OUTCOMES_BAD = ("error", "timeout", "rejected")


def ts(s: str) -> float:
    if s == "now":
        return d.now()
    return datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()


def iso(t: float | None) -> str:
    return "-" if t is None else datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%d %H:%M")


FAILED_QUERIES: list[str] = []


def prom_at(query: str, t: float) -> list[dict[str, Any]]:
    """The query's result at ``t``; a query that fails three times is listed in the report (an
    empty table must never look like "no data")."""
    url = (f"http://127.0.0.1:{d.PORTS['prometheus'][0]}/api/v1/query?"
           + d.urllib.parse.urlencode({"query": query, "time": t}))  # fmt: skip
    for attempt in range(3):
        try:
            return list(d.http("GET", url, timeout=60)["data"]["result"])
        except Exception:
            d.time.sleep(2.0 * (attempt + 1))
    FAILED_QUERIES.append(query)
    return []


def by(rows: list[dict[str, Any]], *labels: str) -> dict[tuple[str, ...], float]:
    out = {}
    for r in rows:
        v = float(r["value"][1])
        if v == v:
            out[tuple(r["metric"].get(lb, "") for lb in labels)] = v
    return out


def load_saved(dirs: list[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    incidents, audit = [], []
    for s in dirs:
        p = Path(s)
        if (p / "incidents.json").exists():
            incidents += json.loads((p / "incidents.json").read_text()) or []
        if (p / "actions.jsonl").exists():
            audit += [json.loads(x) for x in (p / "actions.jsonl").read_text().splitlines() if x]
    return incidents, audit


def rollouts(since: float, until: float) -> list[dict[str, Any]]:
    """Every ReplicaSet (Deployment rollout) and ControllerRevision (StatefulSet rollout) of the
    namespace created in the range. Kubernetes keeps 10 old ReplicaSets per Deployment by
    default, so older rollouts can be missing: the count is a lower bound."""
    out = []
    for kind in ("replicasets", "controllerrevisions"):
        for o in json.loads(d.kubectl("get", kind, "-o", "json"))["items"]:
            m = o["metadata"]
            t = ts(m["creationTimestamp"])
            owner = (m.get("ownerReferences") or [{}])[0]
            if since <= t <= until and owner.get("kind") in ("Deployment", "StatefulSet"):
                out.append({"workload": f"{owner['kind']}/{owner['name']}", "object": m["name"],
                            "created": t, "revision": (m.get("annotations") or {}).get(
                                "deployment.kubernetes.io/revision", o.get("revision"))})  # fmt: skip
    return sorted(out, key=lambda r: r["created"])


def failed_rollout(r: dict[str, Any], window: float) -> bool | None:
    """A Deployment rollout whose ReplicaSet never had all its desired pods ready (from
    kube-state-metrics history); None when the history is not available."""
    if not r["workload"].startswith("Deployment/"):
        return None
    q_ready = (f'max_over_time(kube_replicaset_status_ready_replicas{{namespace="sit",'
               f'replicaset="{r["object"]}"}}[{int(window)}s])')  # fmt: skip
    q_spec = (f'max_over_time(kube_replicaset_spec_replicas{{namespace="sit",'
              f'replicaset="{r["object"]}"}}[{int(window)}s])')  # fmt: skip
    t = min(r["created"] + window, d.now())
    ready, spec = prom_at(q_ready, t), prom_at(q_spec, t)
    if not ready or not spec:
        return None
    want = float(spec[0]["value"][1])
    return want > 0 and float(ready[0]["value"][1]) < want


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--since", default="")
    ap.add_argument("--until", default="now")
    ap.add_argument("--saved", action="append", default=[])
    ap.add_argument("--md", default=str(ROOT / "docs/operations/OWNERSHIP_REPORT.md"))
    a = ap.parse_args()
    fw = d.Forwards()
    fw.ensure()
    try:
        ns = json.loads(d.kubectl("get", "namespace", "sit", "-o", "json"))
        since = ts(a.since) if a.since else ts(ns["metadata"]["creationTimestamp"])
        until = ts(a.until)
        rng = f"{int(until - since)}s"
        slo_cfg = yaml.safe_load((ROOT / "deploy/config/slo.yaml").read_text())
        objectives = {s["name"]: s["objective"] for s in slo_cfg["slos"]}

        # the gateway labels requests by backend; its stream is chat/<backend>
        req = {(f"chat/{b}", o): v for (b, o), v in by(prom_at(
            f"sum by (backend, outcome) (increase(sit_gateway_requests_total[{rng}]))", until),
            "backend", "outcome").items() if b}  # fmt: skip
        streams = sorted({s for s, _ in req if s})
        availability = {}
        for s in streams:
            ok = req.get((s, "ok"), 0.0)
            bad = sum(req.get((s, o), 0.0) for o in OUTCOMES_BAD)
            availability[s] = {"requests": round(sum(v for (st, _), v in req.items() if st == s)),
                               "ok": round(ok), "failed": round(bad),
                               "availability": ok / (ok + bad) if ok + bad else None}  # fmt: skip
        ev = by(prom_at(f"sum by (stream, slo, result) (increase(sit_slo_events_total[{rng}]))",
                        until), "stream", "slo", "result")  # fmt: skip
        attainment = {}
        for (s, slo, _), _v in ev.items():
            good, bad = ev.get((s, slo, "good"), 0.0), ev.get((s, slo, "bad"), 0.0)
            attainment[f"{slo}|{s}"] = {
                "good": round(good), "bad": round(bad), "objective": objectives.get(slo),
                "attained": good / (good + bad) if good + bad else None}  # fmt: skip
        budget = {f"{k[0]}|{k[1]}": v for k, v in by(
            prom_at("sit_slo_budget_consumed_ratio", until), "slo", "stream").items()}  # fmt: skip

        live_inc = d.monitor("/v1/incidents") or []
        live_audit = d.monitor("/v1/audit?n=100000") or []
        saved_inc, saved_audit = load_saved(a.saved)
        seen, incidents = set(), []
        for i in saved_inc + live_inc:
            key = (i["id"], round(i["opened_at"], 3))
            if key not in seen and since <= i["opened_at"] <= until:
                seen.add(key)
                incidents.append(i)
        # a copy saved before a restore overlaps the restored log: count each record once (its
        # chain hash identifies it; the restore drills keep the log, review 02)
        seen_h: set[str] = set()
        audit = []
        for r in saved_audit + live_audit:
            h = str(r.get("hash") or json.dumps(r, sort_keys=True))
            if h not in seen_h and since <= r.get("wall", 0) <= until:
                seen_h.add(h)
                audit.append(r)
        resolved = [i for i in incidents if i.get("resolved_at")]
        ttr = [i["resolved_at"] - i["opened_at"] for i in resolved]
        by_resolver: dict[str, int] = {}
        for i in resolved:
            k = i.get("resolved_by") or "unknown"
            by_resolver[k] = by_resolver.get(k, 0) + 1
        events: dict[str, int] = {}
        for r in audit:
            events[r.get("event", "?")] = events.get(r.get("event", "?"), 0) + 1

        rolls = rollouts(since, until)
        for r in rolls:
            r["failed"] = failed_rollout(r, 1800.0)
        known = [r for r in rolls if r["failed"] is not None]
        days = max((until - since) / 86400, 1e-9)
        report = {
            "generated_at": d.iso(d.now()), "since": d.iso(since), "until": d.iso(until),
            "hours": round((until - since) / 3600, 2),
            "failed_queries": list(FAILED_QUERIES),
            "availability": availability, "slo_attainment": attainment,
            "error_budget_consumed": budget,
            "incidents": {"opened": len(incidents),
                          "by_severity": {s: sum(1 for i in incidents if i["severity"] == s)
                                          for s in ("page", "ticket", "info")},
                          "resolved": len(resolved), "resolved_by": by_resolver,
                          "acknowledged": sum(1 for i in incidents if i.get("acknowledged_at")),
                          "escalated": sum(1 for i in incidents if i.get("escalated")),
                          "time_to_resolve_s": {
                              "median": statistics.median(ttr) if ttr else None,
                              "mean": statistics.fmean(ttr) if ttr else None}},
            "actions": events,
            "deployments": {"count": len(rolls), "per_day": len(rolls) / days,
                            "failed_rollouts": sum(1 for r in known if r["failed"]),
                            "with_history": len(known),
                            "change_failure_rate": (sum(1 for r in known if r["failed"]) / len(known)
                                                    if known else None),
                            "rollouts": [{**r, "created": d.iso(r["created"])} for r in rolls]},
            "manual_interventions": {
                "configuration_reloads": events.get("policy_reloaded", 0),
                "incidents_resolved_by_a_person_or_harness": sum(
                    v for k, v in by_resolver.items() if k not in ("policy", "unknown")),
                "rollouts": len(rolls)},
        }  # fmt: skip
    finally:
        fw.close()
    out = ROOT / "results/operations/ownership"
    out.mkdir(parents=True, exist_ok=True)
    stamp = datetime.fromtimestamp(until, timezone.utc).strftime("%Y-%m-%dT%H%MZ")
    (out / f"{stamp}.json").write_text(json.dumps(report, indent=1, default=str) + "\n")
    Path(a.md).write_text(render(report, f"results/operations/ownership/{stamp}.json"))
    print(Path(a.md))
    return 0


def pct(x: float | None, digits: int = 2) -> str:
    return "-" if x is None else f"{100 * x:.{digits}f}%"


def render(r: dict[str, Any], src: str) -> str:
    L = [
        "# Ownership report: local kind deployment",
        "",
        f"Generated by `scripts/ops/ownership_report.py` at {r['generated_at']} from the platform's "
        f"own records; raw numbers in `{src}`. Do not edit by hand: rerun the script.",
        "",
        f"Period: {r['since']} to {r['until']} ({r['hours']} hours). Environment: one kind node on "
        "a two-vCPU sandbox; traffic is **synthetic** (the load generator) and the period "
        "includes the **injected faults** of the drills and of experiment E1, so availability "
        "and SLO attainment below describe a test environment under deliberate failure, not a "
        "service with users.",
        "",
        *(
            [
                f"**Queries that failed** (their tables are incomplete): "
                f"{'; '.join(f'`{q}`' for q in r['failed_queries'])}",
                "",
            ]
            if r.get("failed_queries")
            else []
        ),
        "## Availability and volume (gateway, per stream)",
        "",
        "| Stream | Requests | OK | Failed (error, timeout, rejected) | Availability |",
        "|---|---|---|---|---|",
    ]
    for s, v in r["availability"].items():
        L.append(
            f"| {s} | {v['requests']} | {v['ok']} | {v['failed']} | {pct(v['availability'], 3)} |"
        )
    if not r["availability"]:
        L.append("| (no gateway counters returned for this period) | | | | |")
    L += ["", "## SLO attainment over the period (monitor's SLO events)", "",
          "Error budget consumed is the monitor's own figure at the end of the period: the bad "
          "requests as a share of the budget of the requests seen so far in the SLO period "
          "(28 days), so over 100% means the period has already spent more than a whole "
          "period's allowance at its traffic so far.", "",
          "| SLO | Stream | Good | Bad | Attained | Objective | Error budget consumed |",
          "|---|---|---|---|---|---|---|"]  # fmt: skip
    for k, v in sorted(r["slo_attainment"].items()):
        slo, s = k.split("|", 1)
        b = r["error_budget_consumed"].get(f"{slo}|{s}")
        L.append(f"| {slo} | {s} | {v['good']} | {v['bad']} | {pct(v['attained'])} | "
                 f"{pct(v['objective'], 1)} | {pct(b, 0) if b is not None else '-'} |")  # fmt: skip
    i = r["incidents"]
    t = i["time_to_resolve_s"]
    L += ["", "## Incidents, mitigations and recoveries", "",
          f"- Incidents opened: {i['opened']} (page {i['by_severity']['page']}, ticket "
          f"{i['by_severity']['ticket']}); resolved: {i['resolved']}; acknowledged: "
          f"{i['acknowledged']}; escalated (page not acknowledged in time): {i['escalated']}.",
          "- Resolved by: " + ", ".join(f"{k} {v}" for k, v in sorted(i["resolved_by"].items()))
          + " (`policy`: the alerts cleared and stayed clear for the hold time, a recovery "
            "without intervention; `drill-harness`: closed at the end of a drill or episode).",
          f"- Time to resolve: median {t['median'] / 60:.1f} min, mean {t['mean'] / 60:.1f} min"
          if t["median"] is not None else "- Time to resolve: no resolved incidents.",
          "- Automatic actions (audit log events): "
          + ", ".join(f"{k} {v}" for k, v in sorted(r["actions"].items())) + "."]  # fmt: skip
    dep = r["deployments"]
    cfr = dep["change_failure_rate"]
    per_day = (f" ({dep['per_day']:.1f} per day)" if r["hours"] >= 24 else
               " (the period is shorter than a day, so no daily rate is given)")  # fmt: skip
    L += ["", "## Changes", "",
          f"- Rollouts (new ReplicaSets and StatefulSet revisions): {dep['count']}{per_day}; "
          "Kubernetes keeps ten old ReplicaSets per Deployment, so this is a lower bound.",
          f"- Failed rollouts (a ReplicaSet that never had all its desired pods ready within 30 "
          f"minutes, from kube-state-metrics): {dep['failed_rollouts']} of {dep['with_history']} "
          f"with history; change failure rate {pct(cfr, 0) if cfr is not None else '-'}. "
          "Deliberately failing rollouts of drill 11 (failed deployment) count here; changes that needed a later fix "
          "are listed by hand in OPERATING_RECORD.md.",
          f"- Manual interventions: {r['manual_interventions']['configuration_reloads']} "
          "configuration reloads, "
          f"{r['manual_interventions']['incidents_resolved_by_a_person_or_harness']} incidents "
          f"closed by a person or the harness, {r['manual_interventions']['rollouts']} rollouts "
          "(every rollout here was started by hand; there is no automated delivery to this "
          "cluster).",
          "", "## Risks", "",
          "See the latest reliability review in `docs/operations/reviews/`.", ""]  # fmt: skip
    return "\n".join(L)


if __name__ == "__main__":
    raise SystemExit(main())
