# Adversarial review 1 (design, code and claims; before any TEST result)

Date: 2026-11-04, written while the testbed campaign was running and before any detector had
been run on campaign data. The reviewer's stance: a skeptical TMLR referee who wants to reject.
Each finding has a severity (**major**, **minor**) and a disposition: **fixed** (with the commit
or file), **analysis** (answered by a pre-registered or labeled post-hoc analysis), or
**limitation** (stated in the paper's limitations section).

## Claims and framing

1. **major — "The theorem is not new."** Delayed-feedback adaptive conformal inference already has
   long-run coverage bounds (`elhalabi2026delayedaci`, `szabadvary2024multistep`), and the
   update is online quantile tracking (`angelopoulos2023pid`). *Disposition: fixed in framing.*
   The paper calls G3 an adaptation and cites the prior results in the method section, the
   guarantee section and the introduction; `docs/NOVELTY.md` lists it under "what we do not
   claim". The contribution is the setting (one-sided, label-selected updates with labels the
   detector derives itself) and the evidence on real traffic.
2. **major — "The guarantee is weak."** A deterministic long-run bound of `55/K` says nothing
   about any single window and nothing about recall; at `K` below about 1,100 the lower side is
   vacuous. *Disposition: fixed in framing.* Section 5 has a "what the theorem does not say"
   paragraph, including that random alarms would also satisfy it. H1 is evaluated on the chained
   tracker (D1), where `K` is in the hundreds, and the per-run results are reported as
   uninformative rather than as support.
3. **major — "A negative H2 would make the method pointless."** If the spread adds nothing, why
   call the system SIT (a pre-tail method)? *Disposition: framing.* The title is a question and
   the protocol commits to reporting the answer either way. The efficiency analysis (Section 5.1)
   was derived before the data and predicts that the level dominates for proportional slowdowns,
   so a negative result is explained, not just observed. The calibration layer is useful
   regardless of which score wins.
4. **minor — Title says "LLM serving", the testbed is a CPU VM with a 360M model.**
   *Disposition: limitation, and stated up front.* The abstract and setup name the hardware and
   model. The GPU replication is scripted (`scripts/gpu_experiment/`) but not run, and the paper
   says so.

## Experimental design

5. **major — External validity of the testbed.** One host, one small model, llama.cpp rather than
   a GPU serving stack, injected stress rather than real tenants. *Disposition: limitation plus
   analysis.* RCAEval (a different system, fault model and metric) is the secondary dataset; the
   GPU runbook is provided; the limitations section lists what the testbed does not represent.
6. **major — The SLO is derived from data.** Setting `T` at the 90th percentile of TRAIN window
   p95 guarantees breaches exist; real SLOs come from product requirements. *Disposition:
   analysis.* Pre-registered sensitivity at the 80th and 95th percentiles
   (`results/testbed-slo80`, `-slo95`).
7. **major — Statistical power.** With 8 TEST runs the number of eligible episodes may be a few
   dozen, so a non-significant McNemar test may simply be underpowered. *Disposition: analysis.*
   Every comparison reports the recall difference with a run-level bootstrap interval, so the
   range of effects compatible with the data is visible; the paper must not read a null as
   "no effect" without that interval.
8. **minor — Horizon and window length are fixed** (`H = 4`, `Δ = 15 s`); no sensitivity analysis
   was pre-registered. *Disposition: limitation.*
9. **minor — Labels from measured latency only** cannot leak detector state, but the "injected"
   attribution uses a 30 s tolerance after an episode ends. *Disposition: reported as
   attribution only, never used for labels or metrics.*
10. **major — Uncontrolled interference from the build session.** The analysis code was written
    on the same 2-vCPU VM while the campaign ran. *Disposition: analysis (post hoc).* CPU-heavy
    commands were wrapped to log their intervals at low priority; `experiments/
    harness_sensitivity.py` recomputes the primary metrics without overlapping windows. Light
    commands were not logged; this is stated.
11. **minor — Cloud steal time.** The VM's hypervisor steal time is outside our control.
    *Disposition: reported* from `sysmon.csv` in `docs/DATA.md`.
12. **minor — Timeouts censor TTFT at 120 s.** In heavy overload, p95 can saturate at the cap.
    *Disposition: harmless for breach detection* (a capped p95 is still above `T`); stated in
    the protocol.

## Baselines and fairness

13. **major — No deep-learning baseline** (LSTM, Transformer forecaster, a time-series
    foundation model, or Seer/Sinan-style models). *Disposition: limitation.* The GBT forecaster
    is the learned baseline under the equal eight-configuration budget; Seer and Sinan need
    traces and hardware counters the testbed does not expose to the monitor.
14. **minor — Native thresholds are strawmen.** *Disposition: framing.* They are reported as the
    uncalibrated defaults a practitioner would use, and all comparisons are made at matched
    calibration. The static detector's native threshold is the common "warn at 80% of the SLO"
    rule (alarm when p95 > 0.8 T); calibrated, it becomes "warn at whatever fraction of the SLO
    gives the chosen false-alarm rate", the strong simple baseline.
15. **minor — Only one shape feature family.** Other shape statistics (p99/p50 ratio, skewness,
    variance of the window) are not tested beyond the two spread pairs in SIT-spread's grid.
    *Disposition: limitation.*

## Code

16. **fixed — Precision pooling.** Per-run precision averaged across runs would weight short runs
    equally; `RunMetrics` now records numerator and denominator (commit 5cdc488).
17. **fixed — Hard-coded theorem numbers in generated captions** would break when sections are
    reordered (commit 5b0aa58).
18. **fixed — Non-deterministic `meta.json`** (wall-clock time) would defeat the reproduce-all
    hash check; timing moved to `timing.json` (commit 39c9844).
19. **checked — Feedback windows equal label-normal windows.** The detector's feedback condition
    (determined, not in breach, next `H` windows determined and breach-free) is the same predicate
    as `labels.window_classes(...) == NORMAL`, and windows within `H` of a run's end receive no
    feedback and are unlabeled, so `K` in the bound equals the count of normal windows used in the
    false-alarm metric. A property test checks the bound in every tracking cell
    (`tests/test_make_tables.py::test_theorem3_holds_in_every_tracking_cell`).
20. **open — Absolute data path for RCAEval** was hard-coded. *Fixed* (commit 50274c8,
    `SIT_RCAEVAL_DIR`).

## What remains for review 2

Review 2 is written after the results exist and checks every claim in the paper against
`results/` and `paper/CLAIMS.md`, the wording of the guarantee against `docs/GUARANTEE.md`,
and whether the discussion over- or under-states the findings.
