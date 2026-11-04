# Bug log

The regression tests referenced below ship with the core library (the Phase 3 pull request).

## Known v1 defects (code not recoverable)

The v1 pre-tail build was never pushed and its sandbox no longer exists (see
`docs/V1_AUDIT.md`), so these defects cannot be reproduced with a failing test against the
original code. v0.1 is a clean reimplementation; for each defect we record the most likely root
cause from the v1 design notes and the v0.1 design choice and regression test that rule out the
same failure class.

| ID | v1 symptom | Likely root cause (from design notes) | v0.1 guard |
|---|---|---|---|
| B1 | "Seconds until breach" estimates of thousands of seconds | Linear extrapolation of the p95 trend to the SLO divides by a near-zero or negative slope, so flat or improving windows produced huge or meaningless times. | v0.1 never extrapolates a time-to-breach. It forecasts the horizon-maximum `log(p95/SLO)` over a fixed `H`-window horizon (`src/sit/models.py`), so lead times are bounded by construction and measured, not predicted (`tests/test_detector_metrics.py::test_metrics_always_and_never_alarm`). |
| B2 | Ablation: the variant *without* the pre-tail signal scored F1 = 1.0 | The ablation scored detections against labels derived from the same simulator state the detector read (label leakage), or a scenario set in which every window was positive. | Labels come only from measured latencies (`src/sit/labels.py`); a test asserts F1 = 1 is reachable only when alarms are confined to pre-breach windows (`test_f1_of_one_requires_alarms_only_on_pre_breach_windows`), and another that features are causal (`test_features_are_causal`). |
| B3 | Covert-interference scenario: many false positives | A fixed z-score threshold, not calibrated to any false-alarm rate, applied to a scenario with heavier noise. | Every threshold is calibrated on held-out normal windows (`src/sit/calibrate.py`); G1-G3 are checked by Monte Carlo and property tests (`tests/test_calibrate.py`). |
| B4 | Bayesian credible interval with lower bound above upper bound | Interval endpoints computed from separately approximated quantities without enforcing order. | v0.1 has no Bayesian scorer. Every interval it reports (Wilson, bootstrap) is property-tested for `lower ≤ estimate ≤ upper` (`test_wilson_interval_ordering_property`), which caught B6 below. |
| B5 | Online scorer RMSE did not converge | SGD on features with weak coupling to the target and no step-size analysis. | v0.1's only online component is the threshold tracker, whose long-run behaviour is a theorem (G3) checked on arbitrary and adversarial sequences (`test_g3_bound_holds_for_arbitrary_sequences`, `test_g3_adversarial_alternating_sequence`). |

## Bugs found during v0.1 development

| ID | Found by | Symptom | Root cause | Fix |
|---|---|---|---|---|
| B6 | property test `test_wilson_interval_ordering_property` (written before the fix) | Wilson interval for `k = 0` had lower bound `2.2e-19 > 0`, so it did not contain the point estimate | floating-point rounding in `center - half` | `src/sit/metrics.py`: exact endpoints at `k = 0` and `k = n`, and clamp so the interval always contains `k/n` |
| B7 | `tests/test_synthetic_io_cli.py` | CLI test fixture wrote `np.float64(...)` into a CSV | `repr` of NumPy scalars in an f-string | convert to Python `float` before formatting (test-only) |
