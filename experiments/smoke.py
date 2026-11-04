"""Smoke reproduction entry point (`make reproduce-smoke`).

Phase 1 placeholder: verifies the package imports. Replaced by the end-to-end smoke pipeline
(calibrate -> detect -> score on the bundled sample) when the evaluation harness lands.
"""

from __future__ import annotations

import sit


def main() -> None:
    print(f"sit {sit.__version__}: smoke ok")


if __name__ == "__main__":
    main()
