"""The platform's ``sit`` commands, run in-process through ``sit.cli.main`` the way an operator
runs them (AUDIT_V3 I39: the command line, the rule generator, the load generator and the demo had
no in-process tests, and the coverage gate failed). Commands that talk to a server run against
real ones: a monitor, a gateway and a stand-in model server on loopback ports, served from an
event loop in a background thread while the test thread blocks in the command."""

from __future__ import annotations

import asyncio
import csv
import json
import random
import socket
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from urllib import request as urlrequest

import pytest
import yaml
from aiohttp import web
from aiohttp.test_utils import TestServer

from sit.cli import main as cli_main
from sit.ops import promgen
from sit.ops.fakeengine import FakeEngine
from sit.ops.gateway import Gateway, GatewayConfig
from sit.ops.loadgen import _content, parse_schedule, prompt_of, run_load, summarize
from sit.ops.service import MonitorService

REPO = Path(__file__).resolve().parents[1]
INGEST, OPER, HOOK, ADMIN = "i" * 32, "o" * 32, "h" * 32, "a" * 32


def _monitor_config(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    for name, tok in (("ingest", INGEST), ("oper", OPER), ("hook", HOOK)):
        (d / name).write_text(tok)
    (d / "slo.yaml").write_text("""\
apiVersion: sit/v1
kind: SLOConfig
revision: s1
slos:
  - name: avail
    sli: {type: availability}
    objective: 0.99
    alerting: {min_events: 2, rules: [{long: 4s, short: 1s, burn_rate: 2, severity: page}]}
""")
    (d / "actions.yaml").write_text("""\
apiVersion: sit/v1
kind: ActionPolicy
actions:
  - name: memo
    kind: memory
    target: {initial: 1}
    desired: 2
    trigger: {alerts: ["*BurnRate"], streams: ["*"]}
    mode: dry_run
""")
    (d / "sit.yaml").write_text("""\
apiVersion: sit/v1
kind: ServiceConfig
revision: t1
engine: {window: 1s, allowed_lateness: 0.5s, request_timeout: 5s, dedup_retention: 10s,
         streams: ["chat/*"]}
alerts: {error_rate_window: 2s, unavailable_window: 2s, n_min: 2}
policy: {group_wait: 0s, group_interval: 1s}
slo_file: slo.yaml
actions_file: actions.yaml
storage: {dir: state, fsync: always, checkpoint_interval: 1h}
server: {listen: "127.0.0.1:0", tick: 0.1s, startup_grace: 0s}
auth: {ingest_token_file: ingest, operator_token_file: oper, webhook_token_file: hook}
outputs_file: outputs.jsonl
""")
    return d / "sit.yaml"


async def _chat(request: web.Request) -> web.StreamResponse:
    """A chat stream with one content delta and the server's usage, as llama.cpp sends it."""
    await request.read()
    resp = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
    await resp.prepare(request)
    await resp.write(b'data: {"choices": [{"delta": {"content": "OK"}}]}\n\n')
    await resp.write(b'data: {"choices": [{"delta": {}}], "usage": {"completion_tokens": 1}}\n\n'
                     b"data: [DONE]\n\n")  # fmt: skip
    await resp.write_eof()
    return resp


class Stack:
    """A monitor, a stand-in model server (completions and chat) and a gateway in front of it,
    served from an event loop in a daemon thread."""

    def __init__(self, tmp: Path) -> None:
        self.cfg = _monitor_config(tmp / "monitor")
        (tmp / "admin").write_text(ADMIN)
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        self.servers: list[TestServer] = []

        async def start() -> None:
            self.svc = MonitorService(self.cfg)
            self.svc.recover()
            mon = TestServer(self.svc.app())
            await mon.start_server()
            await self.svc.start_background()
            engine = FakeEngine(prefill_ms=5, decode_ms=1, slots=2, iters_per_ms=50,
                                admin_token_file=str(tmp / "admin"))  # fmt: skip
            backend = engine.app()
            backend.router.add_post("/v1/chat/completions", _chat)
            eng = TestServer(backend)
            await eng.start_server()
            self.monitor_url = str(mon.make_url("")).rstrip("/")
            gw = Gateway(GatewayConfig({"stable": str(eng.make_url("")).rstrip("/")},
                                       {"stable": 1}, monitor_urls=[self.monitor_url],
                                       monitor_token_file=str(self.cfg.parent / "ingest"),
                                       admin_token_file=str(tmp / "admin"),
                                       health_interval_s=0))  # fmt: skip
            assert gw.emitter is not None
            gw.emitter.flush_interval_s = 0.05
            g = TestServer(gw.app())
            await g.start_server()
            self.gateway_url = str(g.make_url("")).rstrip("/")
            self.servers = [g, eng, mon]

        self.run(start())

    def run(self, coro: Any, timeout: float = 60.0) -> Any:
        return asyncio.run_coroutine_threadsafe(coro, self.loop).result(timeout)

    def close(self) -> None:
        async def stop() -> None:
            await self.svc.shutdown()
            for s in self.servers:
                await s.close()

        try:
            self.run(stop())
        finally:
            self.loop.call_soon_threadsafe(self.loop.stop)
            self.thread.join(10)
            self.loop.close()


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[Stack]:
    s = Stack(tmp_path)
    try:
        yield s
    finally:
        s.close()


def _api(method: str, url: str, token: str, body: Any = None) -> Any:
    req = urlrequest.Request(url, method=method, data=None if body is None else
                             json.dumps(body).encode())  # fmt: skip
    req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", f"Bearer {token}")
    with urlrequest.urlopen(req, timeout=10) as r:
        return json.loads(r.read() or b"null")


def _summaries(n: int, t0: float, fail: float) -> list[dict[str, Any]]:
    """Summary records (three lifecycle events each) on chat/a, the first ``fail`` share failed."""
    return [{"stream": "chat/a", "id": f"r{t0:.3f}-{i}", "outcome": "error" if i < fail * n else
             "ok", "t_arrival": t0 + i * 0.01, "t_first_token": t0 + i * 0.01 + 0.05,
             "t_end": t0 + i * 0.01 + 0.2} for i in range(n)]  # fmt: skip


def _until(check: Callable[[], Any], timeout: float = 20.0) -> Any:
    end = time.time() + timeout
    while time.time() < end:
        got = check()
        if got:
            return got
        time.sleep(0.2)
    raise AssertionError("condition not met in time")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ------------------------------------------------------------------------------------------ gen


def test_gen_reproduces_the_committed_rules_alertmanager_config_and_dashboards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """What scripts/ci/check-generated.sh checks, in-process: the committed files are exactly
    what the generator makes from deploy/config (no hand edits, nothing left unregenerated)."""
    monkeypatch.chdir(REPO)
    rules = tmp_path / "sit-rules.yaml"
    assert cli_main(["gen", "prometheus-rules", "--out", str(rules)]) == 0
    assert rules.read_text() == (REPO / "deploy/prometheus/rules/sit-rules.yaml").read_text()
    am = tmp_path / "alertmanager.yml"
    assert cli_main(["gen", "alertmanager", "--webhook-url", "http://monitor:8080/v1/alertmanager",
                     "--out", str(am)]) == 0  # fmt: skip
    assert am.read_text() == (REPO / "deploy/alertmanager/alertmanager.yml").read_text()
    dash = tmp_path / "dashboards"
    assert cli_main(["gen", "dashboards", "--out", str(dash)]) == 0
    committed = REPO / "deploy/grafana/dashboards"
    names = sorted(p.name for p in committed.iterdir())
    assert sorted(p.name for p in dash.iterdir()) == names and names
    for name in names:
        assert (dash / name).read_text() == (committed / name).read_text(), name
        board = json.loads((dash / name).read_text())
        assert board["uid"] and board["panels"], name
    capsys.readouterr()
    assert cli_main(["gen", "prometheus-rules"]) == 0  # no --out: to standard output
    assert capsys.readouterr().out == rules.read_text()


def test_the_alertmanager_config_follows_the_services_alert_policy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """AUDIT_V3 I41: ``sit gen alertmanager --config`` ignored the file, so Alertmanager grouped
    with the defaults whatever the service's policy said."""
    monkeypatch.chdir(REPO)
    cfg = tmp_path / "sit.yaml"
    cfg.write_text(
        (REPO / "deploy/config/sit.yaml")
        .read_text()
        .replace("group_wait: 30s", "group_wait: 10s")
        .replace("repeat_interval: 4h", "repeat_interval: 2h")
    )
    for name in ("slo.yaml", "actions.yaml"):  # the files it names, next to it
        (tmp_path / name).write_text((REPO / "deploy/config" / name).read_text())
    out = tmp_path / "am.yml"
    assert cli_main(["gen", "alertmanager", "--config", str(cfg), "--out", str(out)]) == 0
    route = yaml.safe_load(out.read_text())["route"]
    assert route["group_wait"] == "10s" and route["repeat_interval"] == "7200s"
    assert route["group_interval"] == "300s" and route["group_by"] == ["stream"]


def test_rules_need_a_histogram_bucket_bound_and_a_gateway_metric(tmp_path: Path) -> None:
    def slo(sli: dict[str, Any]) -> Path:
        p = tmp_path / "slo.yaml"
        p.write_text(yaml.safe_dump({"apiVersion": "sit/v1", "kind": "SLOConfig", "revision": "x",
                                     "slos": [{"name": "s", "objective": 0.95, "sli": sli}]}))  # fmt: skip
        return p

    # a threshold between bucket bounds cannot be counted exactly from a histogram
    with pytest.raises(ValueError, match="not a gateway histogram bucket bound"):
        promgen.prometheus_rules(slo({"type": "latency", "metric": "ttft", "threshold": "1.7s"}))
    with pytest.raises(ValueError, match="the gateway has no queue histogram"):
        promgen.prometheus_rules(slo({"type": "latency", "metric": "queue", "threshold": "1s"}))
    rules = promgen.prometheus_rules(slo({"type": "latency", "metric": "e2e", "threshold": "2s"}),
                                     stream_prefix="api")  # fmt: skip
    exprs = [r["expr"] for g in rules["groups"] for r in g["rules"]]
    assert any('le="2.0"' in e and "sit_gateway_e2e_seconds_bucket" in e for e in exprs)
    assert any('"stream", "api/$1"' in e for e in exprs)  # the engine's stream label


# ------------------------------------------------------------------------------------- validate


def test_validate_names_each_kind_and_lists_every_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(REPO)
    good = ["deploy/config/sit.yaml", "deploy/config/slo.yaml", "deploy/config/actions.yaml",
            "deploy/compose/actions/actions.yaml"]  # fmt: skip
    assert cli_main(["validate", *good]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [ln.split()[0] for ln in out] == ["OK"] * 4
    assert "ServiceConfig revision" in out[0] and "SLOConfig revision" in out[1]
    assert "ActionPolicy" in out[2] and "ActionPolicy" in out[3]

    bad_service = tmp_path / "service.yaml"
    bad_service.write_text(yaml.safe_dump({
        "apiVersion": "sit/v1", "kind": "ServiceConfig", "revision": "",
        "engine": {"window": "ten seconds", "max_streams": -1, "colour": "blue"},
        "alerts": {"window_slo": "soon", "n_min": "many"},
        "policy": ["not", "a", "mapping"],
        "metrics": {"priority_streams": "chat/a"},
        "surprise": 1,
    }))  # fmt: skip
    bad_slo = tmp_path / "slo.yaml"
    bad_slo.write_text(yaml.safe_dump({"apiVersion": "sit/v1", "kind": "SLOConfig",
                                       "revision": "x", "slos": [{"name": "s", "objective": 0.95,
                                       "sli": {"type": "latency", "metric": "tpot",
                                               "threshold": "1s"}}]}))  # fmt: skip
    bad_actions = tmp_path / "actions.yaml"
    bad_actions.write_text(yaml.safe_dump({"apiVersion": "sit/v1", "kind": "ActionPolicy",
                                           "actions": [{"name": "a", "kind": "memory",
                                                        "target": {"initial": 1}, "desired": 2,
                                                        "trigger": {"alerts": ["*"]},
                                                        "mode": "sometimes"}]}))  # fmt: skip
    other = tmp_path / "other.yaml"
    other.write_text("kind: Deployment\n")
    broken = tmp_path / "broken.yaml"
    broken.write_text("a: [unclosed\n")
    missing = tmp_path / "missing.yaml"
    paths = [bad_service, bad_slo, bad_actions, other, broken, missing]
    assert cli_main(["validate", *map(str, paths)]) == 1
    text = capsys.readouterr().out
    assert text.count("FAIL ") == len(paths) and "OK " not in text
    for problem in ("revision must be a non-empty string", "unknown top-level key(s) ['surprise']",
                    "engine has unknown key(s) ['colour']", "policy must be a mapping",
                    "metrics.priority_streams must be a list", "sli.metric must be one of",
                    "unknown kind 'Deployment'"):  # fmt: skip
        assert problem in text, problem
    assert "  - " in text  # every problem of a file on its own line


def test_validate_reports_every_problem_in_an_slo_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """All the mistakes of a file come back at once, one per line, so an operator fixes them in
    one pass; nothing of an invalid file is half-applied."""
    rule = {"long": "1h", "short": "5m", "burn_rate": 2, "severity": "page"}
    doc = {
        "apiVersion": "sit/v2", "kind": "SLOConfig", "revision": "", "extra": 1,
        "slos": [
            "not a mapping",
            {"name": "Bad Name!", "colour": 1, "streams": [], "objective": 1.5,
             "period": "forever", "tier": "gold", "owner": {"team": 3},
             "sli": {"type": "availability", "metric": "ttft", "shade": 1,
                     "exclude_outcomes": ["ok", "error"], "timeouts": "sometimes",
                     "missing": "maybe"},
             "alerting": {"min_events": 0, "rules": [
                 "x", {**rule, "short": "2h", "extra": 1}, {**rule, "long": "soon"},
                 {**rule, "burn_rate": -1}, {**rule, "severity": "loud"},
                 {**rule, "long": "60d"}]}},
            {"name": "lat", "objective": 0.9, "alerting": {"rules": []},
             "sli": {"type": "latency", "metric": "tpot", "threshold": "later",
                     "exclude_outcomes": "error"}},
            {"name": "lat", "objective": 0.9, "sli": "x"},
            {"name": "odd", "objective": 0.9, "sli": {"type": "weird"}, "alerting": ["x"]},
            {"name": "dup", "objective": 0.9, "sli": {"type": "availability"}},
            {"name": "dup", "objective": 0.9, "sli": {"type": "availability"}},
        ],
    }  # fmt: skip
    path = tmp_path / "slo.yaml"
    path.write_text(yaml.safe_dump(doc))
    assert cli_main(["validate", str(path)]) == 1
    text = capsys.readouterr().out
    expected = [
        "unknown top-level key(s) ['extra']", "apiVersion must be 'sit/v1'",
        "revision must be a non-empty string", "slos[0] must be a mapping",
        "slos[1] has unknown key(s) ['colour']", "slos[1].name must match",
        "streams must be a non-empty list of glob patterns",
        "objective must be strictly between 0 and 1", ".period:", ".tier must be one of",
        ".owner must map strings to strings", ".sli has unknown key(s) ['shade']",
        "an availability SLI takes no metric or threshold", "'ok' cannot be excluded",
        "excluding server errors hides failures", ".sli.timeouts must be 'bad' or 'exclude'",
        ".sli.missing must be 'exclude' or 'bad'", ".alerting.min_events must be a positive integer",
        ".alerting.rules[0] must be a mapping", ".alerting.rules[1] has unknown key(s) ['extra']",
        "the short window must be shorter than the long window", ".alerting.rules[2]: ",
        ".burn_rate must be a positive number", ".severity must be one of",
        "the long window exceeds the SLO period", "slo 'lat'.sli.metric must be one of",
        "slo 'lat'.sli.threshold: ", "slo 'lat'.sli.exclude_outcomes must be a list",
        "slo 'lat'.alerting.rules must be a non-empty list",
        "slo 'lat'.sli must be a mapping with a 'type'",
        "slo 'odd'.sli.type must be 'availability' or 'latency'",
        "slo 'odd'.alerting must be a mapping", "duplicate SLO name(s) ['dup']",
    ]  # fmt: skip
    missing = [e for e in expected if e not in text]
    assert not missing, missing
    assert text.count("\n  - ") == len(text.splitlines()) - 1  # one problem per line


# --------------------------------------------------------------------- operator commands, live


def test_operator_commands_against_a_live_monitor(
    stack: Stack,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    url, oper = stack.monitor_url, str(stack.cfg.parent / "oper")
    for _ in range(4):  # failing traffic: the availability burn-rate alert pages
        _api("POST", url + "/v1/events", INGEST, _summaries(20, time.time(), fail=0.5))
        time.sleep(0.6)
    incidents = _until(lambda: _api("GET", url + "/v1/incidents", OPER))
    iid = incidents[0]["id"]
    capsys.readouterr()

    assert cli_main(["status", "--url", url, "--token-file", oper]) == 0
    st = json.loads(capsys.readouterr().out)
    assert st["config_revision"] == "t1" and isinstance(st["alerts"], list)
    with pytest.raises(SystemExit, match="HTTP 401"):  # the status needs the operator token
        cli_main(["status", "--url", url])
    with pytest.raises(SystemExit, match="cannot reach"):
        cli_main(["status", "--url", f"http://127.0.0.1:{_free_port()}", "--token-file", oper])

    assert cli_main(["incidents", "list", "--url", url, "--token-file", oper]) == 0
    assert iid in capsys.readouterr().out
    assert cli_main(["incidents", "show", iid, "--url", url, "--token-file", oper]) == 0
    assert json.loads(capsys.readouterr().out)["id"] == iid
    for op, text in (("ack", None), ("note", "looked at chat/a"), ("classify", "drill"),
                     ("resolve", "traffic stopped")):  # fmt: skip
        args = ["incidents", op, iid, *([text] if text else []), "--url", url, "--token-file",
                oper, "--actor", "tester"]  # fmt: skip
        assert cli_main(args) == 0, op
        assert json.loads(capsys.readouterr().out) == {"ok": True}, op
    with pytest.raises(SystemExit, match="HTTP 400"):  # not a classification: refused
        cli_main(["incidents", "classify", iid, "maybe", "--url", url, "--token-file", oper])
    with pytest.raises(SystemExit, match="an incident id is needed"):
        cli_main(["incidents", "show", "--url", url, "--token-file", oper])
    timeline = _api("GET", f"{url}/v1/incidents/{iid}", OPER)["timeline"]
    assert {"acknowledged", "note", "classified", "resolved"} <= {e["type"] for e in timeline}

    assert cli_main(["kill-switch", "on", "--reason", "test", "--url", url, "--token-file",
                     oper]) == 0  # fmt: skip
    assert json.loads(capsys.readouterr().out)["kill_switch"] is True
    assert cli_main(["kill-switch", "off", "--url", url, "--token-file", oper]) == 0
    assert json.loads(capsys.readouterr().out)["kill_switch"] is False

    # backup, verify, restore, and the restored state read back with the inspection commands
    backups = tmp_path / "backups"
    assert cli_main(["backup", "--url", url, "--token-file", oper, "--out", str(backups),
                     "--outputs"]) == 0  # fmt: skip
    info = json.loads(capsys.readouterr().out)
    archive = Path(info["path"])
    assert archive.parent == backups and info["bytes"] == archive.stat().st_size
    with monkeypatch.context() as m:  # no monitor: the job retries, then fails and says so
        m.setattr(time, "sleep", lambda s: None)
        assert cli_main(["backup", "--url", f"http://127.0.0.1:{_free_port()}", "--token-file",
                         oper, "--out", str(backups)]) == 1  # fmt: skip
    assert "error: backup failed" in capsys.readouterr().err
    assert [p.name for p in backups.iterdir()] == [archive.name]  # nothing partial left behind
    assert cli_main(["restore", str(archive), "--dir", str(tmp_path / "unused"),
                     "--verify-only"]) == 0  # fmt: skip
    verified = json.loads(capsys.readouterr().out)
    assert verified["ok"] is True and verified["checkpoint_seq"] == info["checkpoint_seq"]
    restored = tmp_path / "restored"
    assert cli_main(["restore", str(archive), "--dir", str(restored)]) == 0
    capsys.readouterr()
    assert cli_main(["restore", str(archive), "--dir", str(restored)]) == 1  # state present
    assert "already holds state" in capsys.readouterr().err
    damaged = tmp_path / "damaged.tar.gz"
    damaged.write_bytes(archive.read_bytes()[:-64])
    assert cli_main(["restore", str(damaged), "--dir", str(tmp_path / "x"), "--verify-only"]) == 1
    assert "error:" in capsys.readouterr().err

    newest = sorted((restored / "checkpoints").iterdir())[-1]
    assert cli_main(["checkpoint", str(newest)]) == 0
    assert json.loads(capsys.readouterr().out)["seq"] == info["checkpoint_seq"]
    assert cli_main(["journal", "inspect", str(restored / "journal")]) == 0
    ins = json.loads(capsys.readouterr().out)
    assert ins["last_seq"] == info["journal_last_seq"] and ins["records"] > 0
    replayed = tmp_path / "replayed.jsonl"
    assert cli_main(["journal", "replay", str(restored / "journal"), "--config", str(stack.cfg),
                     "--out", str(replayed)]) == 0  # fmt: skip
    rep = json.loads(capsys.readouterr().out)
    assert rep["outputs"] == len(replayed.read_text().splitlines()) and len(rep["digest"]) == 64

    audit = stack.cfg.parent / "state" / "audit" / "actions.jsonl"
    assert cli_main(["audit", "verify", str(audit)]) == 0
    assert capsys.readouterr().out.startswith("OK ")
    assert cli_main(["audit", "show", str(audit), "-n", "1"]) == 0
    assert len(capsys.readouterr().out.splitlines()) == 1
    edited = tmp_path / "edited.jsonl"
    lines = audit.read_text().splitlines()
    first = json.loads(lines[0])
    first["event"] = "edited"
    edited.write_text("\n".join([json.dumps(first), *lines[1:]]) + "\n")
    assert cli_main(["audit", "verify", str(edited)]) == 1
    assert capsys.readouterr().out.startswith("FAIL ")

    # the monitor's window outputs as a windows CSV (the input of `sit fit`)
    outputs = stack.cfg.parent / "outputs.jsonl"
    assert cli_main(["export-windows", "--outputs", str(outputs), "--stream", "chat/a",
                     "--out", str(tmp_path / "w.csv")]) == 0  # fmt: skip
    info = json.loads(capsys.readouterr().out)
    assert info["stream"] == "chat/a" and info["windows"] > 0 and info["width_s"] == 1.0
    assert cli_main(["export-windows", "--outputs", str(outputs), "--stream", "chat/none",
                     "--out", str(tmp_path / "x.csv")]) == 1  # fmt: skip
    assert "no windows" in capsys.readouterr().err

    # a gate that sees no new traffic has verified nothing, so it fails
    assert cli_main(["slo-gate", "--url", url, "--token-file", oper, "--streams", "chat/a",
                     "--minutes", "0.02", "--interval", "0.3", "--min-requests", "5"]) == 1  # fmt: skip
    gate = json.loads(capsys.readouterr().out)
    assert gate["passed"] is False and gate["samples"] >= 1 and gate["reason"]


def test_probe_checks_the_gateway_and_the_monitor(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    oper = str(stack.cfg.parent / "oper")
    assert cli_main(["probe", "--gateway", stack.gateway_url, "--monitor", stack.monitor_url,
                     "--token-file", oper, "--timeout", "20"]) == 0  # fmt: skip
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] is True
    assert all(c["ok"] for c in res["checks"].values()) and len(res["checks"]) == 3
    # nothing listening: every check fails (after the retries a new pod's first connection gets)
    monkeypatch.setattr(time, "sleep", lambda s: None)
    dead = f"http://127.0.0.1:{_free_port()}"
    assert cli_main(["probe", "--gateway", dead, "--monitor", dead, "--token-file", oper,
                     "--timeout", "2"]) == 1  # fmt: skip
    cap = capsys.readouterr()
    res = json.loads(cap.out)
    assert res["ok"] is False and not any(c["ok"] for c in res["checks"].values())
    assert "retrying after" in cap.err


# -------------------------------------------------------------------------------- load generator


def test_loadgen_records_every_request_from_the_client_side(
    stack: Stack, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "client.csv"
    # 40 requests/s for half a second, then a rate of 0 until the end
    assert cli_main(["loadgen", "--target", stack.gateway_url, "--rate", "40", "--duration", "1",
                     "--schedule", "0.5:0", "--max-tokens", "3", "--prompt-chars", "30",
                     "--seed", "3", "--out", str(out)]) == 0  # fmt: skip
    summary = json.loads(capsys.readouterr().out)
    with open(out) as f:
        rows = list(csv.DictReader(f))
    assert len(rows) == summary["requests"] > 5 and summary["not_sent"] == 0
    assert summary["outcomes"] == {"ok": len(rows)}
    assert all(r["status"] == "200" and r["tokens"] == "3" and r["t_first"] for r in rows)
    assert all(float(r["t_send"]) - float(rows[0]["t_send"]) < 0.6 for r in rows)
    assert summary["ttft_s"]["p50"] is not None and summary["e2e_s"]["p99"] is not None
    # the gateway saw the same requests and told the monitor (its stream is chat/stable)
    streams = _until(lambda: _api("GET", stack.monitor_url + "/v1/streams", OPER).get(
        "chat/stable"))  # fmt: skip
    assert streams


def test_loadgen_classifies_refusals_errors_and_timeouts_and_counts_what_it_did_not_send() -> None:
    async def go() -> None:
        codes = iter([429, 504, 500, 400])

        async def h(request: web.Request) -> web.Response:
            await request.read()
            code = next(codes, None)
            if code is None:
                await asyncio.sleep(1.0)  # beyond the client's timeout
                return web.Response(text="late")
            return web.Response(status=code, text="no")

        app = web.Application()
        app.router.add_post("/v1/completions", h)
        srv = TestServer(app)
        await srv.start_server()
        target = str(srv.make_url("")).rstrip("/")
        try:
            results, not_sent = await run_load(target, 0.5, [(0.0, 40.0)], seed=2,
                                               timeout_s=0.3)  # fmt: skip
            outcomes = summarize(results, not_sent)["outcomes"]
            assert outcomes["rejected"] == 1 and outcomes["error"] == 1
            assert outcomes["client_error"] == 1 and outcomes["timeout"] >= 2
            assert sum(outcomes.values()) == len(results) and not_sent == 0
            # two outstanding at most: the rest of the arrivals are counted, not silently dropped
            results, not_sent = await run_load(target, 0.5, [(0.0, 40.0)], seed=2, timeout_s=2.0,
                                               max_outstanding=2)  # fmt: skip
            assert len(results) == 2 and not_sent > 5
        finally:
            await srv.close()

    asyncio.run(go())


def test_loadgen_can_open_a_connection_per_request() -> None:
    """``--no-keepalive``: through ``kubectl port-forward`` reused keep-alive connections failed
    with no response, so the inference knee opens one connection per request."""

    async def go() -> None:
        ports: list[int] = []

        async def h(request: web.Request) -> web.Response:
            await request.read()
            ports.append(request.transport.get_extra_info("peername")[1])  # type: ignore[union-attr]
            return web.Response(text='data: {"choices": [{"text": "x"}]}\n\ndata: [DONE]\n\n')

        app = web.Application()
        app.router.add_post("/v1/completions", h)
        srv = TestServer(app)
        await srv.start_server()
        target = str(srv.make_url("")).rstrip("/")
        try:
            res, _ = await run_load(target, 0.6, [(0.0, 30.0)], seed=4, keepalive=False)
            assert len(res) > 3 and len(set(ports)) == len(res)  # a new connection each time
            assert all(r.outcome == "ok" and r.tokens == 1 for r in res)
            ports.clear()
            res, _ = await run_load(target, 0.6, [(0.0, 30.0)], seed=4)
            assert len(set(ports)) < len(res)  # the default reuses connections
        finally:
            await srv.close()

    asyncio.run(go())


def test_loadgen_helpers() -> None:
    assert parse_schedule(None, 2.0) == [(0.0, 2.0)]
    assert parse_schedule("300:6,60:3", 2.0) == [(0.0, 2.0), (60.0, 3.0), (300.0, 6.0)]
    assert parse_schedule("0:5", 2.0) == [(0.0, 5.0)]
    assert _content(b'data: {"choices": [{"delta": {"content": "hi"}}]}')
    assert _content(b'data: {"choices": [{"text": "x"}]}')
    assert not _content(b'data: {"choices": [{"delta": {}}]}\ndata: [DONE]')
    assert not _content(b"data: not json\n: comment")
    rng = random.Random(1)
    assert len(prompt_of(rng, 500)) == 500 and len(prompt_of(rng, 10)) == 10
    empty = summarize([], 3)
    assert empty["requests"] == 0 and empty["not_sent"] == 3 and empty["ttft_s"]["p50"] is None


# ------------------------------------------------------------------------------------------ demo


def test_demo_runs_end_to_end_and_writes_its_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``sit demo`` as the README runs it, shortened: five processes, a fault on the canary, the
    record written. Whether the rollback happens within these few seconds is not asserted."""
    out = tmp_path / "demo"
    assert cli_main(["demo", "--out", str(out), "--duration", "6", "--fault-at", "2",
                     "--fault-for", "2", "--seed", "3"]) == 0  # fmt: skip
    summary = json.loads((out / "summary.json").read_text())
    assert summary["client"]["requests"] > 0 and summary["monitor_counts"] is not None
    assert isinstance(summary["final_routing"], dict)
    events = [e["event"] for e in json.loads((out / "timeline.json").read_text())]
    for e in ("load started", "fault injected on canary (work x12, 25% errors)",
              "fault removed from canary", "load finished"):  # fmt: skip
        assert e in events, e
    assert events.index("load started") < events.index("load finished")
    with open(out / "client.csv") as f:
        assert len(list(csv.DictReader(f))) == summary["client"]["requests"]
    assert (out / "timeline.csv").exists() and (out / "config" / "sit.yaml").exists()
    assert "[demo] final routing weights" in capsys.readouterr().out
