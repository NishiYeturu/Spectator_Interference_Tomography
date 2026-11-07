"""The manifest cross-reference check (scripts/ci/check_manifests.py) on the committed model
servers: every llama.cpp container bounds its prompt cache (review 12: the OOM fix of AUDIT_V3
I11 had no regression check)."""

from __future__ import annotations

import copy
import importlib.util
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("check_manifests",
                                               ROOT / "scripts/ci/check_manifests.py")  # fmt: skip
assert _spec and _spec.loader
cm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cm)


def _llm_objects() -> list[dict]:
    text = (ROOT / "deploy/k8s/base/inference/llm.yaml").read_text()
    objs = [o for o in yaml.safe_load_all(text) if o]
    for o in objs:
        o.setdefault("metadata", {})["namespace"] = "sit"
    return objs


def _cache_problems(objs: list[dict]) -> list[str]:
    return [p for p in cm.check(objs, "sit") if "--cache-ram" in p]


def test_every_committed_model_server_bounds_its_prompt_cache() -> None:
    objs = _llm_objects()
    servers = [o for o in objs if o["kind"] == "Deployment"]
    assert {o["metadata"]["name"] for o in servers} >= {"llm-stable", "llm-canary"}
    assert _cache_problems(objs) == []


def test_removing_the_cache_bound_is_reported() -> None:
    objs = copy.deepcopy(_llm_objects())
    for o in objs:
        if o["kind"] == "Deployment":
            for c in o["spec"]["template"]["spec"]["containers"]:
                args = c.get("args", [])
                if "--cache-ram" in args:
                    i = args.index("--cache-ram")
                    del args[i : i + 2]
    problems = _cache_problems(objs)
    assert len(problems) == 2 and all("without --cache-ram" in p for p in problems)
