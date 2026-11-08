"""Render the base manifests with the service image pinned to a released digest.

    python3 scripts/ci/render_release_manifests.py --image ghcr.io/owner/repo@sha256:... > sit.yaml

Uses a temporary overlay over deploy/k8s/base (throwaway secrets are NOT rendered: the Secret
`sit-secrets` is left for the operator to create), checks the result with check_manifests.py,
and prints it. The model and third-party images stay as the base names them; the gke overlay
or the operator pins those.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", required=True)
    ap.add_argument("--kubectl", default="kubectl")
    a = ap.parse_args()
    if not re.fullmatch(r"[a-z0-9./_-]+@sha256:[0-9a-f]{64}", a.image):
        print("--image must be NAME@sha256:<64 hex>", file=sys.stderr)
        return 2
    name, digest = a.image.split("@", 1)
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        shutil.copytree(ROOT / "deploy", work / "deploy")
        ov = work / "deploy/k8s/overlays/release"
        ov.mkdir(parents=True)
        (ov / "kustomization.yaml").write_text(
            "apiVersion: kustomize.config.k8s.io/v1beta1\nkind: Kustomization\n"
            "resources: [../../base]\nnamespace: sit\n"
            f"images:\n  - {{name: sit, newName: {name}, digest: {digest}}}\n"
        )
        out = subprocess.run([a.kubectl, "kustomize", "--load-restrictor", "LoadRestrictionsNone",
                              str(ov)], capture_output=True, text=True, check=True).stdout  # fmt: skip
    rendered = Path(tempfile.mkstemp(suffix=".yaml")[1])
    rendered.write_text(out)
    chk = subprocess.run([sys.executable, str(ROOT / "scripts/ci/check_manifests.py"),
                          "--namespace", "sit", str(rendered)], capture_output=True, text=True)  # fmt: skip
    problems = [ln for ln in chk.stdout.splitlines() if "sit-secrets" not in ln]
    rendered.unlink()
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    sys.stdout.write(
        "# The Secret sit-secrets is not included: create it first (OWNER_MANUAL.md).\n"
    )
    sys.stdout.write(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
