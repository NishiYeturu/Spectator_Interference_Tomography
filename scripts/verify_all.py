"""Run every verification layer of the repository and write machine- and human-readable logs.

    python scripts/verify_all.py                 # everything (about 1.5 hours on 2 CPUs)
    python scripts/verify_all.py --quick         # skip the long reproductions
    python scripts/verify_all.py --only lint,mypy,paper-v2

Each check is run as a subprocess and reported as ``passed``, ``failed`` or ``unavailable``. A
check is ``unavailable`` only when something outside the repository is missing (raw production
traces that are not redistributed, a second Python environment, LaTeX, network access), and the
reason is recorded; nothing is skipped silently. Checks that regenerate committed files then
require ``git diff`` to show no change (wall-clock ``timing.json`` files are restored and not
compared). Output: ``docs/logs/verify_all.json``, ``docs/logs/verify_all.txt`` and one log per
check in ``docs/logs/verify/``.

The reproduction level (``tests/test_reproduce_analyses.py``) is ``bytes`` when the installed
NumPy, pandas, SciPy, scikit-learn and pyarrow match ``requirements-authoring.txt``, and
``decisions`` otherwise; ``--level`` overrides it.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import time
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
LOGS = REPO / "docs" / "logs"
PY = sys.executable
SCRATCH = Path(os.environ.get("SIT_VERIFY_SCRATCH", "/tmp/sit-verify"))
SUPPLEMENT = REPO / "paper" / "build" / "sit-v2-supplement.zip"
RAW = {
    "freeinference": REPO / "data" / "external" / "freeinference",
    "burstgpt": REPO / "data" / "external" / "burstgpt",
    "ghcp": REPO / "data" / "external" / "ghcp",
}
KEY_PACKAGES = ("numpy", "pandas", "scipy", "scikit-learn", "pyarrow")
LEVEL_IN_USE = ["bytes"]  # set by main()
#: Strings that must not appear in the manuscript's sources or text.
PLACEHOLDERS = re.compile(r"NOT YET RUN|\bTODO\b|\bTBD\b|\bXXX\b|\?\?|\[citation needed\]")
#: Status descriptions known to have gone stale before the remediation (audit F15).
STALE = re.compile(
    r"Campaign B is (still )?running|coding-agent TEST (is )?pending|will be run on GPUs|"
    r"GPU (results|campaign) (are|is) (shown|reported) in|equivalence (is )?established",
    re.IGNORECASE,
)


@dataclass
class Check:
    name: str
    layer: str
    cmd: list[str] | None = None
    func: Callable[[], tuple[bool, str]] | None = None
    env: dict[str, str] = field(default_factory=dict)
    timeout: int = 3600
    long: bool = False
    requires: Callable[[], str | None] | None = None  # returns a reason when unavailable
    unchanged: tuple[str, ...] = ()  # paths that must show no git diff afterwards


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True).stdout


def restore_timing() -> None:
    files = [f for f in _git("diff", "--name-only").split() if f.endswith("timing.json")]
    if files:
        subprocess.run(["git", "checkout", "--", *files], cwd=REPO, check=True)


def installed_versions() -> dict[str, str | None]:
    from importlib import metadata

    out: dict[str, str | None] = {}
    for p in KEY_PACKAGES:
        try:
            out[p] = metadata.version(p)
        except metadata.PackageNotFoundError:
            out[p] = None
    return out


def authoring_versions() -> dict[str, str]:
    pins = {}
    for line in (REPO / "requirements-authoring.txt").read_text().splitlines():
        if "==" in line and not line.startswith("#"):
            name, _, ver = line.partition("==")
            pins[name.strip().lower()] = ver.strip()
    return {p: pins.get(p, "") for p in KEY_PACKAGES}


# --- checks implemented here -------------------------------------------------------------------


def latex_references() -> tuple[bool, str]:
    logs = [REPO / "paper" / "v2" / f for f in ("main.log", "main-preprint.log")]
    bad = []
    for log in logs:
        if not log.exists():
            return False, f"{log.relative_to(REPO)} missing: build the papers first"
        text = log.read_text(errors="replace")
        bad += [
            f"{log.name}: {m}"
            for m in re.findall(r"LaTeX Warning: (?:Reference|Citation)[^\n]*undefined", text)
        ]
        if "There were undefined references" in text:
            bad.append(f"{log.name}: undefined references")
    return not bad, "\n".join(bad) or "no undefined reference or citation in the v0.2 builds"


def _pdf_text(pdf: Path) -> str:
    return subprocess.run(["pdftotext", "-layout", str(pdf), "-"], capture_output=True,
                          text=True, check=True).stdout  # fmt: skip


def placeholders() -> tuple[bool, str]:
    hits = []
    for f in sorted((REPO / "paper" / "v2" / "sections").glob("*.tex")):
        for i, line in enumerate(f.read_text().splitlines(), 1):
            code = line.split("%", 1)[0]  # comments may hold notes for the authors
            if PLACEHOLDERS.search(code):
                hits.append(f"{f.relative_to(REPO)}:{i}: {line.strip()[:120]}")
    for pdf in (REPO / "paper" / "v2" / "main.pdf", REPO / "paper" / "v2" / "main-preprint.pdf"):
        if pdf.exists():
            for i, line in enumerate(_pdf_text(pdf).splitlines(), 1):
                if PLACEHOLDERS.search(line):
                    hits.append(f"{pdf.name} text line {i}: {line.strip()[:120]}")
    return not hits, "\n".join(hits) or "no placeholder in the v0.2 sources or PDFs"


def stale_status() -> tuple[bool, str]:
    files = [REPO / "README.md", *sorted((REPO / "docs").glob("*.md")),
             *sorted((REPO / "paper" / "v2" / "sections").glob("*.tex"))]  # fmt: skip
    hits = []
    for f in files:
        for i, line in enumerate(f.read_text().splitlines(), 1):
            if STALE.search(line):
                hits.append(f"{f.relative_to(REPO)}:{i}: {line.strip()[:120]}")
    return not hits, "\n".join(hits) or f"no known stale status phrase in {len(files)} files"


def committed_pdfs() -> tuple[bool, str]:
    """paper/pdf/SHA256SUMS matches the committed files, and the committed v0.2 PDFs have the
    same text as a fresh build of the current sources."""
    out, ok = [], True
    for line in (REPO / "paper" / "pdf" / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split()
        f = REPO / "paper" / "pdf" / name
        actual = hashlib.sha256(f.read_bytes()).hexdigest() if f.exists() else "missing"
        good = actual == digest
        ok &= good
        out.append(f"{'ok  ' if good else 'BAD '} {name}")
    for committed, fresh in (("sit-v2-tmlr.pdf", "v2/main.pdf"),
                             ("sit-v2-preprint.pdf", "v2/main-preprint.pdf")):  # fmt: skip
        c, f = REPO / "paper" / "pdf" / committed, REPO / "paper" / fresh
        if not f.exists():
            ok = False
            out.append(f"BAD  {fresh} not built")
            continue
        same = _pdf_text(c) == _pdf_text(f)
        ok &= same
        out.append(
            f"{'ok  ' if same else 'BAD '} {committed}: text {'equals' if same else 'differs from'} a fresh build"
        )
    return ok, "\n".join(out)


#: Campaign B's registered analysis and its three registered SLO sensitivity analyses.
CAMPAIGN_B_RESULTS = tuple(f"results/testbed-b{v}" for v in ("", "-slo80", "-slo95", "-quiet3"))
#: Post-hoc analyses of the review passes (experiments/review_checks.py). ``membw-timing`` is left
#: out: it measures this host's speed, like the benchmarks, so it cannot regenerate elsewhere.
REVIEW_ANALYSES = ("bb-episode", "cluster-tests", "day-concentration", "gh-stratified", "lead",
                   "lookahead", "matched-config", "production", "sensitivity", "split-order",
                   "spread-raw-holm", "testbed")  # fmt: skip


def review_analyses() -> tuple[bool, str]:
    """Regenerate every post-hoc analysis of the review passes into results/remediation/."""
    ok, out = True, []
    for name in REVIEW_ANALYSES:
        r = subprocess.run([PY, "-m", "experiments.review_checks", name], cwd=REPO,
                           capture_output=True, text=True, timeout=3600)  # fmt: skip
        ok &= r.returncode == 0
        out.append(f"{name}: exit {r.returncode}")
        if r.returncode:
            out.append(r.stdout[-2000:] + r.stderr[-2000:])
    return ok, "\n".join(out)


def campaign_b_planning() -> tuple[bool, str]:
    """Campaign B's pilot summary and power analysis (results/planning/)."""
    ok, out = True, []
    for mod in ("experiments.pilot_b", "experiments.power_b"):
        r = subprocess.run([PY, "-m", mod], cwd=REPO, capture_output=True, text=True,
                           timeout=3600)  # fmt: skip
        ok &= r.returncode == 0
        out.append(f"{mod}: exit {r.returncode}")
        if r.returncode:
            out.append(r.stdout[-2000:] + r.stderr[-2000:])
    return ok, "\n".join(out)


#: The production traces' registered sensitivity and secondary analyses, and the coding agent's
#: post-hoc timestamp analysis: (dataset, output folder, options of experiments.production.run).
PRODUCTION_VARIANTS = (
    ("freeinference", "test-q0.8", ("--slo-q", "0.8", "--primary-alpha-only")),
    ("freeinference", "test-q0.95", ("--slo-q", "0.95", "--primary-alpha-only")),
    ("freeinference", "test-w900", ("--width", "900", "--primary-alpha-only")),
    ("burstgpt", "test-q0.8", ("--slo-q", "0.8", "--primary-alpha-only")),
    ("burstgpt", "test-q0.95", ("--slo-q", "0.95", "--primary-alpha-only")),
    ("burstgpt", "test-w60", ("--width", "60", "--primary-alpha-only")),
    ("ghcp", "test-q0.8", ("--slo-q", "0.8", "--primary-alpha-only")),
    ("ghcp", "test-q0.95", ("--slo-q", "0.95", "--primary-alpha-only")),
    ("ghcp", "test-w60", ("--width", "60")),
    ("ghcp", "test-tsstart", ("--ghcp-timestamp", "start")),
)


def production_variants() -> tuple[bool, str]:
    """Re-run every production sensitivity analysis from raw data, in place, and analyse it."""
    ok, out = True, []
    for ds, sub, opts in PRODUCTION_VARIANTS:
        for cmd in ([PY, "-m", "experiments.production.run", ds, "--test", *opts],
                    [PY, "-m", "experiments.production.analyze", f"results/production/{ds}/{sub}"]):  # fmt: skip
            r = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True, timeout=3600)
            ok &= r.returncode == 0
            out.append(f"{' '.join(cmd[2:])}: exit {r.returncode}")
            if r.returncode:
                out.append(r.stdout[-2000:] + r.stderr[-2000:])
    return ok, "\n".join(out)


#: The production traces' development-period explorations, integrity counts and post-hoc
#: analyses (experiments/production/). The pre-TEST rehearsal runs are left out: their outputs are
#: records of the registration and are not results (FreeInference's predates two metadata fields).
PRODUCTION_SECONDARY = ("fi_counts", "fi_dev", "bg_dev", "bg_q2_check", "ghcp_dev", "ghcp_days",
                        "guarantee", "episode_lengths", "spread_raw", "spread_vs_static", "gentd26")  # fmt: skip


def production_secondary() -> tuple[bool, str]:
    """Regenerate the production traces' development, integrity and post-hoc analyses."""
    ok, out = True, []
    for name in PRODUCTION_SECONDARY:
        r = subprocess.run([PY, "-m", f"experiments.production.{name}"], cwd=REPO,
                           capture_output=True, text=True, timeout=3600)  # fmt: skip
        ok &= r.returncode == 0
        out.append(f"{name}: exit {r.returncode}")
        if r.returncode:
            out.append(r.stdout[-2000:] + r.stderr[-2000:])
    return ok, "\n".join(out)


def ghcp_conversion() -> tuple[bool, str]:
    """Convert the coding-agent archives again, after checking each against its committed SHA-256,
    into a scratch folder, and compare the call tables with the ones the registered analysis read
    (``data/external/ghcp/calls_all``) and the record with ``results/production/ghcp/convert_all.json``.
    With ``rerun-ghcp-from-raw-data`` this covers the whole chain from the published archives."""
    import pandas as pd

    sys.path.insert(0, str(REPO))
    from experiments.production import ghcp

    sub, out, ok, rec = "calls_all_verify", [], True, {}
    try:
        for d in ghcp.DATES:  # one at a time: an archive's calls take a few GB in memory
            rec[d] = ghcp.convert(d, None, sub)
            same = pd.read_parquet(ghcp.RAW / sub / f"date={d}.parquet").equals(
                pd.read_parquet(ghcp.RAW / "calls_all" / f"date={d}.parquet")
            )
            ok &= same
            out.append(f"{d}: {rec[d]['calls']} calls, {'same table' if same else 'TABLE DIFFERS'}")
    finally:
        shutil.rmtree(ghcp.RAW / sub, ignore_errors=True)
    committed = json.loads((REPO / "results/production/ghcp/convert_all.json").read_text())
    ok &= rec == committed
    out.append(
        f"conversion record {'matches' if rec == committed else 'DIFFERS FROM'} the committed one"
    )
    return ok, "\n".join(out)


def supplement_size() -> tuple[bool, str]:
    if not SUPPLEMENT.exists():
        return False, "supplement not built"
    size = SUPPLEMENT.stat().st_size
    with zipfile.ZipFile(SUPPLEMENT) as z:
        n = len(z.infolist())
    good = size <= 100 * 1024 * 1024
    return good, f"{SUPPLEMENT.name}: {size / 2**20:.1f} MiB, {n} entries (TMLR limit 100 MB)"


def production_check() -> tuple[bool, str]:
    """Run the independent production recomputation and require no mismatch."""
    r = subprocess.run([PY, "-B", "-m", "experiments.reverify.production"], cwd=REPO,
                       capture_output=True, text=True, timeout=7200)  # fmt: skip
    if r.returncode != 0:
        return False, r.stdout[-3000:] + r.stderr[-3000:]
    res = json.loads((REPO / "results" / "reverify" / "production.json").read_text())
    mism: list[str] = []
    n = 0

    def walk(o: Any, path: str) -> None:
        nonlocal n
        if isinstance(o, dict):
            if "comparisons" in o and isinstance(o.get("mismatched"), list):
                n += int(o["comparisons"])
                mism.extend(f"{path}: {m}" for m in o["mismatched"])
            for k, v in o.items():
                walk(v, f"{path}/{k}")

    walk(res, "")
    # The file records each dataset's run time; restore the committed one.
    subprocess.run(["git", "checkout", "--", "results/reverify/production.json"], cwd=REPO)
    return not mism, f"{n} comparisons, {len(mism)} mismatched" + (
        "\n" + "\n".join(mism[:50]) if mism else ""
    )


def compare_regenerated(paths: tuple[str, ...], level: str) -> tuple[bool, str]:
    """After a regeneration: at level bytes every file must be unchanged; at the other levels a
    changed file must agree with the committed one to a relative 1e-9 (identical, equal or close,
    ``experiments.reverify.rerun``) and is then restored."""
    changed = [f for f in _git("diff", "--name-only", "--", *paths).split() if f]
    if not changed:
        return True, ""
    if level == "bytes":
        return False, "regenerated files differ from the committed ones:\n" + _git(
            "diff", "--stat", "--", *changed
        )
    sys.path.insert(0, str(REPO))
    from experiments.reverify.rerun import REPRODUCED, _compare_file

    SCRATCH.mkdir(parents=True, exist_ok=True)
    ok, out = True, []
    for f in changed:
        old = SCRATCH / ("committed_" + f.replace("/", "_"))
        old.write_bytes(subprocess.run(["git", "show", f"HEAD:{f}"], cwd=REPO, capture_output=True,
                                       check=True).stdout)  # fmt: skip
        res = _compare_file(old, REPO / f)
        good = res["status"] in REPRODUCED
        ok &= good
        out.append(f"{'ok ' if good else 'BAD'} {f}: {json.dumps(res)[:300]}")
        if good:
            subprocess.run(["git", "checkout", "--", f], cwd=REPO, check=True)
    return ok, "regenerated files compared with the committed ones:\n" + "\n".join(out)


def dependency_floors() -> tuple[bool, str]:
    """The fast tests under SIT_FLOORS_PYTHON, which must have exactly the versions
    requirements-floors.txt pins (the oldest pyproject.toml declares); the versions it ran with
    are the log's first and last lines."""
    py = os.environ["SIT_FLOORS_PYTHON"]
    lines = (REPO / "requirements-floors.txt").read_text().splitlines()
    pins = dict(s.split("==") for s in lines if s.strip() and not s.startswith("#"))
    probe = ("import importlib.metadata as m, json, platform, sys; print(json.dumps({'python': "
             "platform.python_version(), **{d: m.version(d) for d in sys.argv[1:]}}))")  # fmt: skip
    got = json.loads(subprocess.run([py, "-c", probe, *pins], capture_output=True, text=True,
                                    check=True).stdout)  # fmt: skip
    head = f"Python {got['python']}: " + ", ".join(f"{d} {got[d]}" for d in pins)
    wrong = [f"{d} {got[d]} (pinned {v})" for d, v in pins.items() if got[d] != v]
    if wrong:
        return False, f"{head}\nnot the declared floors: {', '.join(wrong)}"
    r = subprocess.run([py, "-m", "pytest", "-p", "no:cacheprovider", "-rs", "-m",
                        "not slow and not e2e"], cwd=REPO, capture_output=True, text=True,
                       timeout=3600)  # fmt: skip
    out = r.stdout + ("\n" + r.stderr if r.stderr else "")
    return r.returncode == 0, f"{head}\n{out}\n{head}"


def git_clean() -> tuple[bool, str]:
    restore_timing()
    status = [s for s in _git("status", "--porcelain").splitlines()
              if not s[3:].startswith(("docs/logs/", "paper/build/"))]  # fmt: skip
    return not status, "\n".join(
        status
    ) or "working tree clean apart from docs/logs and paper/build"


# --- requirements -----------------------------------------------------------------------------


def need_raw(name: str) -> Callable[[], str | None]:
    def f() -> str | None:
        p = RAW[name]
        return None if p.exists() and any(p.iterdir()) else (
            f"raw {name} trace not present at {p.relative_to(REPO)} (not redistributed; "
            "python -m scripts.data.download_all)")  # fmt: skip

    return f


def need_all_raw() -> str | None:
    missing = [n for n in RAW if need_raw(n)()]
    return f"raw traces missing: {', '.join(missing)}" if missing else None


def need_tool(tool: str) -> Callable[[], str | None]:
    return lambda: None if shutil.which(tool) else f"{tool} not installed"


def need_floors_python() -> str | None:
    p = os.environ.get("SIT_FLOORS_PYTHON")
    if not p:
        return ("set SIT_FLOORS_PYTHON to a Python with exactly requirements-floors.txt and the "
                "package (pip install --no-deps -e .) installed; CI's job dependency-floors builds one")  # fmt: skip
    return None if Path(p).exists() else f"{p} does not exist"


def need_network() -> str | None:
    try:
        import urllib.request

        urllib.request.urlopen("https://doi.org/10.1145/3711896.3737413", timeout=10)
        return None
    except Exception as e:
        return f"no network access to doi.org ({type(e).__name__})"


# --- the matrix -------------------------------------------------------------------------------


def checks(level: str) -> list[Check]:
    pytest = [PY, "-m", "pytest", "-p", "no:cacheprovider", "-rs", "-rw"]
    rem = [Check(f"remediation-{c}", "scientific reproduction",
                 [PY, "-m", "experiments.remediation_checks", c],
                 unchanged=("results/remediation",), long=c == "zscore")
           for c in ("zscore", "bg-shift", "intervals", "tracker-reach", "boot-units")]  # fmt: skip
    return [
        Check(
            "lint",
            "python quality",
            [PY, "-m", "ruff", "check", "src", "tests", "experiments", "scripts"],
        ),
        Check(
            "format",
            "python quality",
            [PY, "-m", "ruff", "format", "--check", "src", "tests", "experiments", "scripts"],
        ),
        Check("mypy", "python quality", [PY, "-m", "mypy"]),
        Check(
            "tests-fast",
            "python quality",
            [
                *pytest,
                "-m",
                "not slow and not e2e",
                "--cov=sit",
                "--cov-report=term",
                "--cov-fail-under=90",
            ],
            timeout=3600,
        ),
        Check(
            "tests-slow",
            "scientific reproduction",
            [*pytest, "-m", "slow"],
            env={"SIT_REPRODUCTION_LEVEL": level},
            timeout=7200,
            long=True,
            unchanged=("results/reverify/campaign_b.json",),
        ),
        Check("tests-e2e", "gpu workflow", [*pytest, "-m", "e2e"], timeout=3600, long=True),
        Check(
            "tests-dependency-floors",
            "python quality",
            func=dependency_floors,
            requires=need_floors_python,
        ),
        Check(
            "v0.1-manifest",
            "scientific reproduction",
            [PY, "-m", "experiments.reproduce_all", "--check"],
            timeout=10800,
            long=True,
        ),
        Check(
            "v0.2-macros-and-tables",
            "scientific reproduction",
            [PY, "-m", "experiments.make_tables_v2"],
            unchanged=("paper/generated",),
        ),
        Check("v0.2-figures", "scientific reproduction", [PY, "-m", "experiments.make_figures_v2"]),
        Check(
            "sketch-validation",
            "scientific reproduction",
            [PY, "-m", "experiments.sketch_validation"],
            unchanged=("results/sketch_validation",),
            long=True,
        ),
        Check(
            "dependence-and-coverage-simulation",
            "scientific reproduction",
            [PY, "-m", "experiments.dependence"],
            unchanged=("results/dependence",),
            long=True,
        ),
        *rem,
        Check(
            "campaign-b-registered-analyses",
            "scientific reproduction",
            [PY, "-m", "experiments.campaign_b", "--stage", "all"],
            unchanged=CAMPAIGN_B_RESULTS,
        ),
        Check(
            "review-analyses",
            "scientific reproduction",
            func=review_analyses,
            unchanged=("results/remediation",),
        ),
        Check(
            "positive-control",
            "scientific reproduction",
            [PY, "-m", "experiments.positive_control"],
            unchanged=("results/remediation",),
        ),
        Check(
            "theory-efficiency",
            "scientific reproduction",
            [PY, "-m", "experiments.theory_v2"],
            unchanged=("results/theory",),
        ),
        Check(
            "mixture-simulation",
            "scientific reproduction",
            [PY, "-m", "experiments.mixture"],
            unchanged=("results/theory",),
        ),
        Check(
            "reliability-scenarios",
            "scientific reproduction",
            [PY, "-m", "experiments.reliability"],
            unchanged=("results/reliability",),
        ),
        Check(
            "campaign-b-planning",
            "scientific reproduction",
            func=campaign_b_planning,
            unchanged=("results/planning",),
        ),
        Check(
            "independent-campaign-b",
            "scientific reproduction",
            [PY, "-m", "experiments.reverify.campaign_b", "--check"],
            unchanged=("results/reverify/campaign_b.json",),
        ),
        Check(
            "independent-production",
            "scientific reproduction",
            func=production_check,
            requires=need_all_raw,
            long=True,
        ),
        *[
            Check(
                f"rerun-{ds}-from-raw-data",
                "scientific reproduction",
                [
                    PY,
                    "-m",
                    "experiments.reverify.rerun",
                    ds,
                    *(["--accept-float-differences"] if level == "decisions" else []),
                    # the committed record names the authoring environment; elsewhere write aside
                    *([] if level == "bytes" else ["--report", str(SCRATCH / f"rerun_{ds}.json")]),
                ],
                # Campaign B's raw request logs are committed; the production traces are not
                requires=None if ds == "campaign-b" else need_raw(ds),
                long=True,
                timeout=7200,
                unchanged=(f"results/reverify/rerun_{ds}.json",),
            )
            for ds in ("campaign-b", "freeinference", "burstgpt", "ghcp")
        ],
        Check(
            "ghcp-conversion-from-archives",
            "scientific reproduction",
            func=ghcp_conversion,
            requires=need_raw("ghcp"),
            long=True,
        ),
        Check(
            "production-sensitivity-from-raw-data",
            "scientific reproduction",
            func=production_variants,
            requires=need_all_raw,
            long=True,
            unchanged=tuple(f"results/production/{ds}/{sub}" for ds, sub, _ in PRODUCTION_VARIANTS),
        ),
        Check(
            "production-secondary-analyses",
            "scientific reproduction",
            func=production_secondary,
            requires=need_all_raw,
            long=True,
            unchanged=("results/production",),
        ),
        Check(
            "paper-v2", "publication", ["make", "-C", "paper", "v2"], requires=need_tool("latexmk")
        ),
        Check(
            "paper-v2-preprint",
            "publication",
            ["make", "-C", "paper", "v2-preprint"],
            requires=need_tool("latexmk"),
        ),
        Check(
            "paper-v2-arxiv",
            "publication",
            ["make", "-C", "paper", "v2-arxiv"],
            requires=need_tool("latexmk"),
        ),
        Check("latex-references", "publication", func=latex_references),
        Check("main-text-length", "publication", [PY, "paper/check_pages.py"]),
        Check("placeholders", "publication", func=placeholders, requires=need_tool("pdftotext")),
        Check("stale-status", "publication", func=stale_status),
        Check(
            "committed-pdfs", "publication", func=committed_pdfs, requires=need_tool("pdftotext")
        ),
        Check(
            "anonymous-supplement",
            "publication",
            ["bash", "scripts/release/anonymous_supplement.sh", str(SUPPLEMENT)],
        ),
        Check("supplement-size", "publication", func=supplement_size),
        Check(
            "anonymity-scan",
            "publication",
            [
                PY,
                "scripts/release/anonymity_scan.py",
                "--pdf",
                "paper/v2/main.pdf",
                "--zip",
                str(SUPPLEMENT),
                "--json",
                "docs/logs/anonymity_scan.json",
            ],
            requires=need_tool("pdfinfo"),
        ),
        Check(
            "citations-resolve",
            "publication",
            [PY, "-m", "scripts.verify_references", "paper/references.bib"],
            requires=need_network,
            timeout=1800,
        ),
        Check("git-clean", "repository", func=git_clean),
    ]


def run(c: Check, logdir: Path) -> dict[str, Any]:
    t0 = time.time()
    rec: dict[str, Any] = {
        "name": c.name,
        "layer": c.layer,
        "command": " ".join(c.cmd) if c.cmd else f"{c.func.__name__}()",
    }  # type: ignore[union-attr]
    reason = c.requires() if c.requires else None
    if reason:
        rec.update(status="unavailable", reason=reason, seconds=0.0)
        return rec
    dirty = [p for p in c.unchanged if _git("diff", "--name-only", "--", p).strip()]
    if dirty:
        rec.update(status="failed", returncode=1, seconds=0.0,
                   tail=[f"uncommitted changes in {', '.join(dirty)} before the check"])  # fmt: skip
        return rec
    if c.func:
        try:
            ok, text = c.func()
        except Exception as e:  # report, do not hide
            ok, text = False, f"{type(e).__name__}: {e}"
        rc = 0 if ok else 1
    else:
        env = {**os.environ, **c.env}
        try:
            r = subprocess.run(c.cmd, cwd=REPO, capture_output=True, text=True, timeout=c.timeout,
                               env=env)  # type: ignore[arg-type]  # fmt: skip
            rc, text = r.returncode, r.stdout + ("\n" + r.stderr if r.stderr else "")
        except subprocess.TimeoutExpired as e:
            rc, text = 124, f"timed out after {c.timeout} s\n{e.stdout or ''}"
    restore_timing()
    if c.unchanged:
        same, detail = compare_regenerated(c.unchanged, LEVEL_IN_USE[0])
        if detail:
            text += "\n\n" + detail
        if not same:
            rc = rc or 1
    lines = text.splitlines()
    (logdir / f"{c.name}.log").write_text("\n".join(lines[-400:]) + "\n")
    rec.update(status="passed" if rc == 0 else "failed", returncode=rc,
               seconds=round(time.time() - t0, 1), tail=lines[-12:],
               log=str((logdir / f"{c.name}.log").relative_to(REPO)))  # fmt: skip
    if c.env:
        rec["env"] = c.env
    return rec


def main() -> None:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    ap.add_argument("--quick", action="store_true", help="skip the long reproductions")
    ap.add_argument("--only", default="", help="comma-separated check names")
    ap.add_argument(
        "--skip", default="", help="comma-separated check names to leave out (recorded)"
    )
    ap.add_argument("--log-name", default="verify_all",
                    help="name of the JSON and text logs in docs/logs/ (a partial run can log apart)")  # fmt: skip
    ap.add_argument("--level", choices=["bytes", "close", "decisions"], default=None)
    a = ap.parse_args()
    inst, auth = installed_versions(), authoring_versions()
    level = a.level or ("bytes" if inst == auth else "decisions")
    LEVEL_IN_USE[0] = level
    todo = checks(level)
    if a.only:
        names = set(a.only.split(","))
        unknown = names - {c.name for c in todo}
        if unknown:
            ap.error(f"unknown checks: {sorted(unknown)}")
        todo = [c for c in todo if c.name in names]
    skipped = set(filter(None, a.skip.split(",")))
    unknown = skipped - {c.name for c in todo}
    if unknown:
        ap.error(f"unknown checks to skip: {sorted(unknown)}")
    logdir = LOGS / "verify"
    logdir.mkdir(parents=True, exist_ok=True)
    head = {"commit": _git("rev-parse", "HEAD").strip(), "dirty": bool(_git("status", "--porcelain").strip()),
            "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "python": platform.python_version(),
            "machine": platform.machine(), "packages": inst, "authoring_packages": auth,
            "reproduction_level": level, "quick": a.quick}  # fmt: skip
    results = []
    for c in todo:
        if c.name in skipped:
            results.append({"name": c.name, "layer": c.layer, "status": "not run",
                            "reason": "--skip (logged apart)"})  # fmt: skip
            continue
        if a.quick and c.long:
            results.append({"name": c.name, "layer": c.layer, "status": "not run",
                            "reason": "--quick"})  # fmt: skip
            continue
        print(f"[{time.strftime('%H:%M:%S')}] {c.name} ...", flush=True)
        rec = run(c, logdir)
        results.append(rec)
        print(f"[{time.strftime('%H:%M:%S')}] {c.name}: {rec['status']}"
              + (f" ({rec.get('reason')})" if rec.get("reason") else f" in {rec['seconds']} s"), flush=True)  # fmt: skip
    head["finished"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    counts = {
        s: sum(r["status"] == s for r in results)
        for s in ("passed", "failed", "unavailable", "not run")
    }
    report = {**head, "summary": counts, "checks": results}
    (LOGS / f"{a.log_name}.json").write_text(json.dumps(report, indent=1) + "\n")
    lines = [f"# scripts/verify_all.py at {head['commit'][:7]}{' (uncommitted changes)' if head['dirty'] else ''}",
             f"# {head['started']} to {head['finished']}; Python {head['python']} on {head['machine']}; "
             f"reproduction level {level}",
             f"# packages: {', '.join(f'{k} {v}' for k, v in inst.items())}",
             f"# summary: {counts}", ""]  # fmt: skip
    for r in results:
        extra = r.get("reason") or (f"{r['seconds']} s" if "seconds" in r else "")
        lines.append(f"{r['status']:12s} {r['name']:38s} {r['layer']:24s} {extra}")
        if r["status"] == "failed":
            lines += [f"    | {t}" for t in r.get("tail", [])]
    (LOGS / f"{a.log_name}.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if counts["failed"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
