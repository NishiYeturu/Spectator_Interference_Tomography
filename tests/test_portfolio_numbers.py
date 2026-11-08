"""The drill figures quoted in the portfolio are the ones the drill records give (review 12, R10
and V7): `scripts/ops/portfolio_numbers.py --check` fails when a passage drifts from them."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_portfolio_drill_figures_match_the_records() -> None:
    r = subprocess.run([sys.executable, str(ROOT / "scripts/ops/portfolio_numbers.py"), "--check"],
                       capture_output=True, text=True, cwd=ROOT)  # fmt: skip
    assert r.returncode == 0, r.stderr


def test_the_portfolio_has_no_unfilled_placeholders() -> None:
    for name in ("RESUME.md", "PROJECT_SUMMARY.md", "INTERVIEW_PREP.md", "VERIFICATION_PLAN.md"):
        text = (ROOT / "docs/portfolio" / name).read_text()
        assert "{{" not in text and "Draft (" not in text, name
