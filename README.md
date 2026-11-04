# SIT — calibrated early warning of tail-latency SLO breaches

SIT watches the per-window latency distribution of a shared LLM inference service and raises an
alert when a p95 latency SLO breach is likely within the next few windows. Alarm thresholds are
calibrated so the false-alarm rate on breach-free windows is controlled at a level you choose.

> **Status:** v0.1 under active development. Results, figures and the paper land with the
> pre-registered evaluation; see `docs/STATE.md` for progress.

## Repository layout

| Path | Contents |
|---|---|
| `src/sit/` | The library: quantile sketches, precursor signals, calibrated alarms, streaming detector |
| `tests/` | Unit, property-based and regression tests |
| `experiments/` | One config + one command per experiment; saved raw outputs |
| `scripts/` | Testbed, data download and GPU-runbook scripts |
| `paper/` | LaTeX manuscript; every figure and table is generated from saved results |
| `docs/` | Protocol, guarantee, decisions, audit, review notes |
| `experimental/` | Legacy and future-work code, not part of v0.1 claims |

## Development

```bash
python -m pip install -e ".[dev,eval,testbed]"
make lint typecheck test
```

## License

Apache-2.0. See `LICENSE`.
