"""``sit`` subcommands of the operations platform (registered by :func:`sit.cli.build_parser`).

Run ``sit <command> --help`` for the options. Every command here does real work; there are no
placeholders (``tests/test_ops_cli.py`` runs each one).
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

__all__ = ["add_commands"]


def _token(path: str | None) -> str | None:
    return Path(path).read_text().strip() if path else None


def _http(method: str, url: str, token: str | None = None, body: Any = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    req = urlrequest.Request(url, data=data, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urlrequest.urlopen(req, timeout=15) as r:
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
                log_level=a.log_level)  # fmt: skip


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
                prompt_chars=a.prompt_chars, seed=a.seed, max_outstanding=a.max_outstanding)  # fmt: skip


def _noise(a: argparse.Namespace) -> int:
    from sit.ops.noise import run

    logging.basicConfig(level=a.log_level, format="%(asctime)s %(name)s %(message)s")
    return run(a.mode, a.ramp, a.intensity, size_mib=a.size_mib, duration_s=a.duration)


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
