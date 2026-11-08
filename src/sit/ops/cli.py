"""``sit`` subcommands of the operations platform (registered by :func:`sit.cli.build_parser`).

Run ``sit <command> --help`` for the options. Every command here does real work; there are no
placeholders. ``tests/test_ops_cli.py`` runs each one in-process, against live servers where it
talks to one, except the three long-running servers (``serve``, ``gateway`` and ``fake-engine``,
which its demo test starts as processes) and ``noise`` (``tests/test_ops_units.py`` runs it, not
through the command line, because it installs signal handlers).
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path
from typing import Any
from urllib import error as urlerror
from urllib import request as urlrequest

from sit.ops.urls import http_url

__all__ = ["add_commands"]


def _token(path: str | None) -> str | None:
    return Path(path).read_text().strip() if path else None


def _open(req: urlrequest.Request | str, timeout: float, attempts: int = 1) -> Any:
    """``urlopen`` that retries a failed *connection* (refused, unreachable, DNS) up to
    ``attempts`` times, 3 s apart; an HTTP error answer is never retried. A scheduled job's new
    pod can find its first connection refused for a few seconds while the network policy is being
    programmed for it (OPERATING_RECORD Run 2, 06:17-06:40); one refusal is not an outage."""
    import time as _time

    for i in range(attempts):
        try:
            return urlrequest.urlopen(req, timeout=timeout)  # nosec B310
        except urlerror.HTTPError:
            raise
        except (urlerror.URLError, ConnectionError) as e:
            if i == attempts - 1:
                raise
            print(f"retrying after: {e}", file=sys.stderr)
            _time.sleep(3.0)
    raise AssertionError("unreachable")


def _http(method: str, url: str, token: str | None = None, body: Any = None,
          attempts: int = 1) -> Any:  # fmt: skip
    data = None if body is None else json.dumps(body).encode()
    req = urlrequest.Request(http_url(url), data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with _open(req, 15, attempts) as r:
            return json.loads(r.read() or b"null")
    except urlerror.HTTPError as e:
        raise SystemExit(
            f"HTTP {e.code} from {url}: {e.read()[:300].decode(errors='replace')}"
        ) from e
    except urlerror.URLError as e:
        raise SystemExit(f"cannot reach {url}: {e.reason}") from e


# ------------------------------------------------------------------------------------------ commands


def _serve(a: argparse.Namespace) -> int:
    from sit.ops.service import main

    return main(a.config, a.log_level, a.actions_file)


def _gateway(a: argparse.Namespace) -> int:
    from sit.ops.gateway import main

    return main(a.listen, a.backend, a.weight or [], stream_prefix=a.stream_prefix,
                monitor_urls=a.monitor or [], monitor_token_file=a.monitor_token_file,
                admin_token_file=a.admin_token_file, max_concurrency=a.max_concurrency,
                max_queue=a.max_queue, queue_timeout_s=a.queue_timeout,
                first_token_timeout_s=a.first_token_timeout, total_timeout_s=a.total_timeout,
                max_output_tokens=a.max_output_tokens, log_level=a.log_level)  # fmt: skip


def _fake(a: argparse.Namespace) -> int:
    from sit.ops.fakeengine import main

    faults = {"slowdown": a.fault_slowdown, "error_rate": a.fault_error_rate,
              "stall_s": a.fault_stall, "midstream_error_rate": a.fault_midstream}  # fmt: skip
    return main(a.listen, prefill_ms=a.prefill_ms, prefill_ms_per_char=a.prefill_ms_per_char,
                decode_ms=a.decode_ms, slots=a.slots, faults=faults,
                admin_token_file=a.admin_token_file, model=a.model, log_level=a.log_level)  # fmt: skip


def _loadgen(a: argparse.Namespace) -> int:
    from sit.ops.loadgen import main

    return main(a.target, a.rate, a.duration, a.out, a.schedule, max_tokens=a.max_tokens,
                prompt_chars=a.prompt_chars, seed=a.seed, max_outstanding=a.max_outstanding,
                ignore_eos=a.ignore_eos, keepalive=not a.no_keepalive)  # fmt: skip


def _noise(a: argparse.Namespace) -> int:
    from sit.ops.noise import run

    logging.basicConfig(level=a.log_level, format="%(asctime)s %(name)s %(message)s")
    return run(a.mode, a.ramp, a.intensity, size_mib=a.size_mib, duration_s=a.duration)


def _backup(a: argparse.Namespace) -> int:
    from sit.ops.backup import BackupError, verify_backup, write_backup

    req = urlrequest.Request(http_url(a.url.rstrip("/") + "/v1/backup"
                                      + ("?outputs=1" if a.outputs else "")))  # fmt: skip
    req.add_header("Authorization", f"Bearer {_token(a.token_file)}")
    try:
        # streamed to disk and verified there: the job's memory does not grow with the state
        # (review 02, defect 4)
        with _open(req, 300, attempts=3) as r:
            path = write_backup(r, a.out, keep=a.keep)
        manifest = verify_backup(path)
    except (urlerror.URLError, OSError, BackupError) as e:
        print(f"error: backup failed: {e}", file=sys.stderr)
        return 1
    print(json.dumps({"path": str(path), "bytes": path.stat().st_size,
                      "checkpoint_seq": manifest["checkpoint"]["seq"],
                      "journal_last_seq": manifest.get("journal_last_seq"),
                      "files": len(manifest["files"])}))  # fmt: skip
    return 0


def _restore(a: argparse.Namespace) -> int:
    from sit.ops.backup import BackupError, restore_backup, verify_backup

    try:
        if a.verify_only:
            m = verify_backup(a.archive)
            print(json.dumps({"ok": True, "checkpoint_seq": m["checkpoint"]["seq"],
                              "files": sorted(m["files"])}))  # fmt: skip
            return 0
        print(json.dumps(restore_backup(a.archive, a.dir, force=a.force)))
    except (OSError, BackupError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


def _probe(a: argparse.Namespace) -> int:
    """Exit 0 if a short completion streams through the gateway and the monitor is ready and
    applying events; print what was checked as one JSON line either way."""
    import time as _time

    out: dict[str, Any] = {"checks": {}}
    ok = True
    t0 = _time.time()
    body = json.dumps({"model": "probe", "stream": True, "max_tokens": 4,
                       "messages": [{"role": "user", "content": "Say OK."}]}).encode()  # fmt: skip
    req = urlrequest.Request(http_url(a.gateway.rstrip("/") + "/v1/chat/completions"), data=body,
                             method="POST", headers={"Content-Type": "application/json"})  # fmt: skip
    try:
        with _open(req, a.timeout, attempts=3) as r:
            text = r.read().decode("utf-8", "replace")
        good = r.status == 200 and '"content"' in text
        out["checks"]["gateway_completion"] = {"ok": good, "seconds": round(_time.time() - t0, 3)}
        ok &= good
    except (urlerror.URLError, OSError) as e:
        out["checks"]["gateway_completion"] = {"ok": False, "error": str(e)}
        ok = False
    try:
        with _open(http_url(a.monitor.rstrip("/") + "/readyz"), 10, attempts=3) as r:
            out["checks"]["monitor_ready"] = {"ok": r.status == 200}
            ok &= r.status == 200
    except (urlerror.URLError, OSError) as e:
        out["checks"]["monitor_ready"] = {"ok": False, "error": str(e)}
        ok = False
    if a.token_file:
        try:
            st = _http("GET", a.monitor.rstrip("/") + "/v1/status", _token(a.token_file),
                       attempts=3)  # fmt: skip
            applied = (st.get("counts") or {}).get("applied", 0)
            out["checks"]["monitor_status"] = {"ok": True, "applied": applied,
                                               "alerts_firing": st.get("alerts_firing")}  # fmt: skip
        except (Exception, SystemExit) as e:  # a failed read is a failed check, still reported
            out["checks"]["monitor_status"] = {"ok": False, "error": str(e)}
            ok = False
    out["ok"] = bool(ok)
    print(json.dumps(out))
    return 0 if ok else 1


def _slo_gate(a: argparse.Namespace) -> int:
    from sit.ops.gate import run_gate

    res = run_gate(a.url, _token(a.token_file), [x for x in a.streams.split(",") if x],
                   a.minutes, a.max_error_ratio, a.max_breach_windows, a.min_requests,
                   a.interval)  # fmt: skip
    print(json.dumps(res.as_dict()))
    return 0 if res.passed else 1


def _export_windows(a: argparse.Namespace) -> int:
    from sit.ops.export import export_windows

    try:
        info = export_windows(a.outputs, a.stream, a.metric, a.out, a.t_from, a.t_to)
    except (OSError, ValueError, KeyError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(info))
    return 0


def _validate(a: argparse.Namespace) -> int:
    import yaml

    rc = 0
    for p in a.paths:
        path = Path(p)
        try:
            doc = yaml.safe_load(path.read_text())
        except (OSError, yaml.YAMLError) as e:
            print(f"FAIL {p}: {e}")
            rc = 1
            continue
        kind = doc.get("kind") if isinstance(doc, dict) else None
        try:
            if kind == "ServiceConfig":
                from sit.ops.config import load_service_config

                cfg = load_service_config(path)
                print(f"OK   {p}: ServiceConfig revision {cfg.revision}, "
                      f"{len(cfg.slos.slos) if cfg.slos else 0} SLOs, window {cfg.engine.width_s:g}s")  # fmt: skip
            elif kind == "SLOConfig":
                from sit.ops.slo import load_slo_config

                slos = load_slo_config(path)
                print(f"OK   {p}: SLOConfig revision {slos.revision}, "
                      f"{', '.join(s.name for s in slos.slos)}")  # fmt: skip
            elif kind == "ActionPolicy":
                from sit.ops.actions import load_action_specs

                specs = load_action_specs(doc)
                print(
                    f"OK   {p}: ActionPolicy, " + ", ".join(f"{s.name} ({s.mode})" for s in specs)
                )
            else:
                print(f"FAIL {p}: unknown kind {kind!r} (ServiceConfig, SLOConfig, ActionPolicy)")
                rc = 1
        except ValueError as e:
            problems = getattr(e, "problems", None) or str(e).split("; ")
            print(f"FAIL {p}:")
            for x in problems:
                print(f"  - {x}")
            rc = 1
    return rc


def _status(a: argparse.Namespace) -> int:
    print(json.dumps(_http("GET", a.url.rstrip("/") + "/v1/status", _token(a.token_file)),
                     indent=2))  # fmt: skip
    return 0


def _incidents(a: argparse.Namespace) -> int:
    base = a.url.rstrip("/") + "/v1/incidents"
    tok = _token(a.token_file)
    if a.op == "list":
        rows = _http("GET", base, tok)
        for r in rows:
            print(f"{r['id']}  {r['state']:<12} {r['severity']:<6} {json.dumps(r['key'])}  "
                  f"opened {r['opened_at']:.0f}")  # fmt: skip
        return 0
    if not a.id:
        raise SystemExit("an incident id is needed")
    if a.op == "show":
        print(json.dumps(_http("GET", f"{base}/{a.id}", tok), indent=2, default=str))
        return 0
    body: dict[str, Any] = {"actor": a.actor}
    if a.op == "note":
        body["text"] = a.text or ""
    if a.op == "classify":
        body["classification"] = a.text or ""
    if a.op == "resolve":
        body["reason"] = a.text or ""
    print(json.dumps(_http("POST", f"{base}/{a.id}/{a.op}", tok, body)))
    return 0


def _kill(a: argparse.Namespace) -> int:
    body = {"engaged": a.state == "on", "reason": a.reason, "actor": a.actor}
    print(json.dumps(_http("POST", a.url.rstrip("/") + "/v1/actions/kill-switch",
                           _token(a.token_file), body), indent=2))  # fmt: skip
    return 0


def _audit(a: argparse.Namespace) -> int:
    from sit.ops.actions import verify_audit_log

    ok, n, last, problem = verify_audit_log(a.path)
    if a.op == "verify":
        print(f"{'OK' if ok else 'FAIL'} {a.path}: {n} records verified"
              + (f"; {problem}" if problem else f"; last hash {last}"))  # fmt: skip
        return 0 if ok else 1
    for line in Path(a.path).read_text().splitlines()[-a.n :]:
        print(line)
    return 0 if ok else 1


def _journal(a: argparse.Namespace) -> int:
    from sit.ops.journal import Journal

    j = Journal(a.dir)
    if a.op == "inspect":
        j.open()
        kinds: dict[str, int] = {}
        first = None
        n = 0
        for rec in j.read():
            first = rec.seq if first is None else first
            kinds[rec.kind] = kinds.get(rec.kind, 0) + 1
            n += 1
        print(json.dumps({"records": n, "first_seq": first, "last_seq": j.last_seq,
                          "kinds": kinds, "bytes": j.size_bytes(),
                          "torn_bytes_repaired": j.repaired_bytes}, indent=2))  # fmt: skip
        j.close()
        return 0
    # replay: rebuild the engine from the journal alone and print a digest of the outputs
    from sit.ops.config import load_service_config
    from sit.ops.engine import Engine
    from sit.ops.replay import apply_record, output_digest

    cfg = load_service_config(a.config)
    from sit.ops.service import load_detectors

    eng = Engine(cfg.engine, cfg.slos, load_detectors(cfg))
    j.open()
    outs: list[Any] = []
    for rec in j.read():
        outs.extend(apply_record(eng, rec))
    j.close()
    if a.out:
        with open(a.out, "w") as f:
            for o in outs:
                d = o.as_dict() if hasattr(o, "as_dict") else dict(o.__dict__)
                f.write(json.dumps({"type": type(o).__name__, **d}, default=str) + "\n")
    print(json.dumps({"outputs": len(outs), "digest": output_digest(outs),
                      "incidents": len(eng.incidents.incidents)}))  # fmt: skip
    return 0


def _checkpoint(a: argparse.Namespace) -> int:
    from sit.ops.state import read_header

    print(json.dumps(read_header(a.path), indent=2))
    return 0


def _gen(a: argparse.Namespace) -> int:
    from sit.ops import promgen

    if a.what == "prometheus-rules":
        text = promgen.prometheus_rules_yaml(a.slo, a.stream_prefix)
    elif a.what == "alertmanager":
        text = promgen.alertmanager_yaml(a.config, a.webhook_url)
    else:
        promgen.write_dashboards(Path(a.out or "dashboards"))
        print(f"wrote dashboards to {a.out or 'dashboards'}")
        return 0
    if a.out:
        Path(a.out).write_text(text)
        print(f"wrote {a.out}")
    else:
        sys.stdout.write(text)
    return 0


def _demo(a: argparse.Namespace) -> int:
    from sit.ops.demo import main

    return main(Path(a.out), a.duration, a.fault_at, a.fault_for, a.seed)


# ---------------------------------------------------------------------------------------- registry


def add_commands(sub: Any) -> None:
    def common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--log-level", default="INFO")

    p = sub.add_parser("serve", help="run the monitoring service")
    p.add_argument("--config", required=True)
    p.add_argument("--actions-file", help="use this action policy instead of the config's")
    common(p)
    p.set_defaults(func=_serve)

    p = sub.add_parser("gateway", help="run the LLM gateway (measurement point)")
    p.add_argument("--listen", default="0.0.0.0:8000")
    p.add_argument("--backend", action="append", required=True, help="name=url (repeatable)")
    p.add_argument("--weight", action="append", help="name=weight (repeatable)")
    p.add_argument("--stream-prefix", default="chat")
    p.add_argument("--monitor", action="append", help="monitor URL per shard, in shard order")
    p.add_argument("--monitor-token-file")
    p.add_argument("--admin-token-file")
    p.add_argument("--max-concurrency", type=int, default=8)
    p.add_argument("--max-queue", type=int, default=32)
    p.add_argument("--queue-timeout", type=float, default=10.0)
    p.add_argument("--first-token-timeout", type=float, default=30.0)
    p.add_argument("--total-timeout", type=float, default=120.0)
    p.add_argument("--max-output-tokens", type=int,
                   help="refuse requests whose max_tokens is above this (400)")  # fmt: skip
    common(p)
    p.set_defaults(func=_gateway)

    p = sub.add_parser("fake-engine", help="run the CPU-work stand-in inference server")
    p.add_argument("--listen", default="0.0.0.0:8080")
    p.add_argument("--prefill-ms", type=float, default=20.0)
    p.add_argument("--prefill-ms-per-char", type=float, default=0.02)
    p.add_argument("--decode-ms", type=float, default=8.0)
    p.add_argument("--slots", type=int, default=2)
    p.add_argument("--model", default="fake")
    p.add_argument("--admin-token-file")
    p.add_argument("--fault-slowdown", type=float, default=1.0)
    p.add_argument("--fault-error-rate", type=float, default=0.0)
    p.add_argument("--fault-stall", type=float, default=0.0)
    p.add_argument("--fault-midstream", type=float, default=0.0)
    common(p)
    p.set_defaults(func=_fake)

    p = sub.add_parser("loadgen", help="open-loop Poisson load with client-side records")
    p.add_argument("--target", required=True)
    p.add_argument("--rate", type=float, default=1.0)
    p.add_argument("--duration", type=float, default=60.0)
    p.add_argument("--schedule", help="offset:rate,... (seconds:requests per second)")
    p.add_argument("--max-tokens", type=int, default=32)
    p.add_argument("--prompt-chars", type=int, default=200)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--max-outstanding", type=int, default=256)
    p.add_argument("--ignore-eos", action="store_true",
                   help="ask the server to generate all --max-tokens tokens (llama.cpp's "
                        "ignore_eos), so every request has a first token")  # fmt: skip
    p.add_argument(
        "--no-keepalive",
        action="store_true",
        help="a new connection per request (measuring through kubectl port-forward)",
    )
    p.add_argument("--out")
    p.set_defaults(func=_loadgen)

    p = sub.add_parser(
        "noise", help="noisy neighbour for drills: ramped CPU or memory-bandwidth load"
    )
    p.add_argument("--mode", choices=["cpu", "membw"], default="membw")
    p.add_argument("--ramp", type=float, default=240.0, help="seconds to reach full intensity")
    p.add_argument("--intensity", type=float, default=1.0, help="duty cycle at full load (0-1]")
    p.add_argument("--size-mib", type=int, default=64, help="array size for membw")
    p.add_argument("--duration", type=float, help="stop after this many seconds")
    common(p)
    p.set_defaults(func=_noise)

    p = sub.add_parser(
        "backup", help="fetch a backup of a running monitor's state into a directory"
    )
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--token-file", required=True)
    p.add_argument("--out", required=True, help="directory for backup-<time>.tar.gz files")
    p.add_argument("--keep", type=int, default=7, help="newest backups to keep")
    p.add_argument("--outputs", action="store_true", help="include the window outputs file")
    p.set_defaults(func=_backup)

    p = sub.add_parser("restore", help="restore a backup into a state directory (monitor stopped)")
    p.add_argument("archive")
    p.add_argument("--dir", required=True, help="the monitor's storage directory")
    p.add_argument("--force", action="store_true", help="move existing state aside and restore")
    p.add_argument("--verify-only", action="store_true", help="check the archive and stop")
    p.set_defaults(func=_restore)

    p = sub.add_parser("probe", help="scheduled health check: one request through the gateway, "
                                     "and the monitor's readiness and status")  # fmt: skip
    p.add_argument("--gateway", default="http://localhost:8000")
    p.add_argument("--monitor", default="http://localhost:8080")
    p.add_argument("--token-file", help="operator token for the monitor's status")
    p.add_argument("--timeout", type=float, default=60.0)
    p.set_defaults(func=_probe)

    p = sub.add_parser("slo-gate", help="verify SLOs for a while after a deployment or canary; "
                                        "exit 1 on a page, a fast signal or too many errors")  # fmt: skip
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--token-file")
    p.add_argument("--streams", required=True, help="comma-separated streams to watch")
    p.add_argument("--minutes", type=float, default=10.0)
    p.add_argument("--max-error-ratio", type=float, default=0.01)
    p.add_argument("--max-breach-windows", type=int, default=1)
    p.add_argument("--min-requests", type=int, default=20)
    p.add_argument("--interval", type=float, default=15.0)
    p.set_defaults(func=_slo_gate)

    p = sub.add_parser("export-windows",
                       help="write one stream's windows from the monitor's outputs file as a "
                            "windows CSV (input to `sit fit`)")  # fmt: skip
    p.add_argument("--outputs", required=True, help="the service's outputs_file (JSON lines)")
    p.add_argument("--stream", required=True)
    p.add_argument("--metric", default="ttft", choices=["ttft", "e2e", "queue"])
    p.add_argument("--from", dest="t_from", type=float, help="first window start (epoch s)")
    p.add_argument("--to", dest="t_to", type=float, help="end of the range (epoch s, exclusive)")
    p.add_argument("--out", required=True)
    p.set_defaults(func=_export_windows)

    p = sub.add_parser("validate", help="validate ServiceConfig, SLOConfig and ActionPolicy files")
    p.add_argument("paths", nargs="+")
    p.set_defaults(func=_validate)

    p = sub.add_parser("status", help="show a running monitor's status")
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--token-file")
    p.set_defaults(func=_status)

    p = sub.add_parser("incidents", help="list, show and operate on incidents")
    p.add_argument("op", choices=["list", "show", "ack", "note", "resolve", "classify"])
    p.add_argument("id", nargs="?")
    p.add_argument("text", nargs="?", help="note text, classification, or resolution reason")
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--token-file")
    p.add_argument("--actor", default="operator")
    p.set_defaults(func=_incidents)

    p = sub.add_parser("kill-switch", help="engage or release the action kill switch")
    p.add_argument("state", choices=["on", "off"])
    p.add_argument("--reason", default="")
    p.add_argument("--actor", default="operator")
    p.add_argument("--url", default="http://localhost:8080")
    p.add_argument("--token-file")
    p.set_defaults(func=_kill)

    p = sub.add_parser("audit", help="verify or show the action audit log")
    p.add_argument("op", choices=["verify", "show"])
    p.add_argument("path")
    p.add_argument("-n", type=int, default=20)
    p.set_defaults(func=_audit)

    p = sub.add_parser("journal", help="inspect or replay a journal directory")
    p.add_argument("op", choices=["inspect", "replay"])
    p.add_argument("dir")
    p.add_argument("--config", help="service configuration (replay)")
    p.add_argument("--out", help="write the replayed outputs as JSON lines")
    p.set_defaults(func=_journal)

    p = sub.add_parser("checkpoint", help="show an engine checkpoint's header")
    p.add_argument("path")
    p.set_defaults(func=_checkpoint)

    p = sub.add_parser("gen", help="generate Prometheus rules, Alertmanager config, dashboards")
    p.add_argument("what", choices=["prometheus-rules", "alertmanager", "dashboards"])
    p.add_argument("--slo", default="deploy/config/slo.yaml")
    p.add_argument("--config", default="deploy/config/sit.yaml")
    p.add_argument("--webhook-url", default="http://sit-monitor:8080/v1/alertmanager")
    p.add_argument("--stream-prefix", default="chat", help="the gateway's --stream-prefix")
    p.add_argument("--out")
    p.set_defaults(func=_gen)

    p = sub.add_parser("demo", help="run a local end-to-end demo with an injected fault")
    p.add_argument("--out", default="demo-output")
    p.add_argument("--duration", type=float, default=420.0)
    p.add_argument("--fault-at", type=float, default=150.0)
    p.add_argument("--fault-for", type=float, default=120.0)
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(func=_demo)
