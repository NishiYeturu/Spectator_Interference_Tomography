# Changelog

## 0.1.0 (2026-11-04)

First release: a single contribution, calibrated early warning of p95 latency SLO breaches.

- `sit` library: streaming detector with self-derived delayed labels; bounded quantile-sketch
  windows; split-conformal, PAC and delayed-feedback tracking calibration (guarantees in
  `docs/GUARANTEE.md`); SIT-forecast, SIT-level and SIT-spread scores; seven classical
  baselines; Prometheus histogram adapter; command-line interface.
- CPU LLM-serving testbed (llama.cpp, Azure LLM inference trace replay, seeded noisy neighbor)
  and the 28-run pre-registered campaign with its raw data.
- Pre-registered evaluation harness, RCAEval RE2 benchmark evaluation, synthetic checks,
  efficiency analysis, and a reproduction pipeline with a SHA-256 manifest.
- Paper sources (TMLR, preprint, arXiv bundle, workshop version), claims table, reviews and
  release documentation.

Earlier numbers from the project's first version are withdrawn; see `docs/V1_AUDIT.md`.
