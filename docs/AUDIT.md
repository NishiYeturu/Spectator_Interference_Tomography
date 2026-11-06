# Audit of SIT v0.1 (Stage 1 of the v0.2 revision)

Started 2026-11-04 14:15 MST on `main` at `b7eefe3`, frozen as the branch `archive/v0.1.0`
(the session cannot create tags). This audit checks v0.1's claims against its code, data and
proofs before anything is changed. It is an internal check by the AI system that built v0.1, not
independent peer review; the items marked **[human]** need an independent expert.

How it was done:

- **Reproduction.** `python -m experiments.reproduce_all --overhead` regenerated every result from
  the committed raw data (`data/testbed/campaign-2026-11/`, RCAEval RE2 OB/TT, synthetic seeds);
  `--check` then reproduced all 84 entries of `results/MANIFEST.sha256` byte for byte
  (2026-11-04 12:17-12:37 MST). A fresh clone in a new environment passed lint, mypy, 132 tests
  (98.27% coverage of `src/sit`) and the smoke run.
- **Provenance.** `docs/PROTOCOL.md` was committed at 00:13 MST (`bda2f26`); the campaign that
  produced the data started at 02:03 MST (`campaign.log`); deviations D1-D7 are dated in
  `docs/DEVIATIONS.md`.
- **Mathematics.** Theorem 1 was re-derived from the definitions without reading the existing
  proof first, and the implementation's update order was checked line by line
  (`src/sit/detector.py`, `src/sit/calibrate.py`); see A1 and `docs/PROOFS_V2.md`.
- **Counting units.** 80,640 requests in 28 runs; 1,960 windows of which 434 are normal TEST
  windows; 98 injected disturbances; **6** eligible TEST breach episodes (+1 REPLICATION). The
  number that limits every comparison of detectors is the last one.

Severity: **Critical** changes or removes a headline conclusion; **Major** materially weakens one;
**Moderate** affects interpretation or a secondary claim; **Minor** is presentation.

## Findings

| ID | Where (paper; code) | Claim in v0.1 | Evidence | Reproduced | Math | Statistics | Threats | Severity | Correction in v0.2 | Changes a v0.1 result? |
|---|---|---|---|---|---|---|---|---|---|---|
| A1 | §5 Thm 1, App. A; `calibrate.py`, `detector.py` | Delayed-feedback tracking keeps the long-run FA rate within `(B/eta+H+1)/K` of alpha for every sequence | Proof; `h1_bound.csv` (every cell holds) | Yes | **Correct.** Re-derived: thresholds stay in `[-eta*alpha(H+1), B+eta(1-alpha)(H+1)]`, updates telescope. The constant can be tightened to `(B/eta + (H+1)max(alpha,1-alpha))/K`. Implementation order (decide at t, then apply the label of t-H) matches the proof. Holds under selective feedback, any score-label dependence, NaN/inf mapping, undetermined windows | Deterministic; no inference involved | Bound is vacuous per run (K 39-66, bound 0.83-1.41) and loose chained (K 434, +/-12.7 points); says nothing about recall or short-term rates | Moderate | Full proof with every assumption; variable-delay extension; a sequence attaining the bound up to the `H+1` term; recovery-time bound after a shift; adversarial property tests | No (presentation) |
| A2 | §7.1; `evaluate.py` | Chained tracking held 10 detectors at 5.1-7.6% (alpha 5%) | `pooled.csv` | Yes | -- | Wilson intervals treat 434 autocorrelated windows as independent; one chain is one realization | All ten above target: a systematic upward bias, plausibly from the CAL-B starting threshold and the climb after shifts (A1, recovery) | Moderate | Run-level bootstrap interval for the chained rate; report the bias and its mechanism | No |
| A3 | §7.2; `paired.csv` | H2 (spread adds early warning) not supported | McNemar p = 1 on 6 episodes; 7 with REPLICATION | Yes | -- | **The test could not reject**: SIT-level detected 6/6, and exact McNemar rejects at 0.05 only if all 6 are discordant. 0/6 discordant still allows a 45.9% discordant share | Few breaches because the SLO was 13.49 s (A5) | **Critical** for the strength of the main conclusion | Campaign B: pre-registered, at least 40 eligible TEST episodes targeted, an equivalence-style bound on the recall gain (`PROTOCOL_B.md`); v0.1 wording "could not have shown a gain" stays | Strengthens/replaces the evidence, not the v0.1 numbers |
| A4 | §6, §7; `selection.csv` | Configurations selected on CAL-A | CAL-A held 0 eligible episodes; every grid tied; first configuration kept (D3.13) | Yes | -- | Selection was vacuous; SIT-spread ran with its heaviest smoothing | Baseline results are default-configuration results | Major | Campaign B CAL-A sized to hold eligible episodes; report selection outcomes | No (already disclosed in v0.1) |
| A5 | §7 campaign; D7 | SLO T = 13.49 s from the pre-registered rule | `meta.json`; harness-free 5.70 s / 12.68 s | Yes | -- | -- | Build-machine activity in two TRAIN runs may have raised T; a 13.49 s TTFT objective is not a credible production SLO (normal p95 is about 0.4-1 s) | Major (construct validity) | Campaign B: clean TRAIN, SLO rule fixed before any run, operational reading of T reported | No |
| A6 | §7.4; `testbed-shift` | H4 transfer to a second model | 0 eligible SHIFT-TEST episodes; PAC infinite at alpha <= 5% | Yes | -- | H4 recall not evaluable; chained FA 0.0-14.7% on 116 windows | -- | Major for H4 | Reported as not evaluable; second-model and GPU runs specified, not run (`scripts/gpu_experiment/`) | No |
| A7 | §7.2 injection view; D3.12 | Spread unusual first more often after injections, p95 crosses inside the horizon | 17 vs 10 of 47 (p = 0.25); p95 ahead 2-3 windows before all 7 breach-preceding injections | Yes | -- | Exploratory (specified after RCAEval results); small; first crossing against each statistic's own 95th percentile | Alternative explanations not separated (ramp speed, SLO level, window alignment) | Moderate | Pre-registered in Campaign B as confirmatory, stratified by ramp duration | No |
| A8 | §6 statistics | McNemar, Wilcoxon, Holm | `paired.csv` | Yes | -- | Episodes within a run, and repeated breaches within one RCAEval fault, are dependent; Holm only within dataset and tracker | -- | Moderate | Campaign B adds first-episode-only tests and a run-level bootstrap for every paired difference | No |
| A9 | Tables `tab_paired_*` | Bootstrap CI on recall differences | 2000 resamples of runs | Yes | -- | On the testbed only 4 runs hold episodes: intervals are unstable | -- | Moderate | Campaign B: 14 TEST runs, each expected to hold episodes | No |
| A10 | §5.1, App. A; `theory.py` | Spread adds at most 3.7% effective sample size | `efficiency.csv`; two rows re-derived by hand in review 2 | Yes | Correct for i.i.d. requests within a window and location-scale changes | -- | Does not cover mixtures, slow subpopulations or queueing transitions, where widening could precede the tail | Moderate (scope) | New theory: conditions under which a spread carries incremental information (mixtures; `PROOFS_V2.md`, `theory.py`) | No |
| A11 | §7.4 H5; `overhead.py` | 36 us per window update, 1,282 bytes per stream | `overhead.csv` (median, p99) | Yes (timings excluded from the manifest) | -- | One machine, one run of the benchmark, no distribution of repeated runs | Python reference implementation only; no scaling, allocation or per-request hot-path measurement | Moderate | Benchmark suite: repeated runs, p50/p95/p99/max, thousands of streams, memory, per-request path; native component only if justified | No |
| A12 | §4.4; `sketch.py` | Streaming deployment uses a DDSketch | Unit tests on accuracy | Partly | 1% relative error by construction | -- | Results use exact quantiles; whether sketch quantiles change alarm decisions was never measured | Moderate | Replay TEST runs through sketch and exact paths; count decision disagreements | No |
| A13 | §6.1 testbed | Real LLM serving under injected contention | Raw data in `data/testbed/` | Yes | -- | -- | Client on the contended host; random-token prompts; lengths divided by 32; ignore-EOS; 2-vCPU VM; synthetic neighbor | Moderate (external validity) | Stated in limitations up front; GPU and second-engine matrix specified as pending | No |
| A14 | §7.3, App. C RCAEval | Static p95 beat SIT-forecast on Train Ticket | Holm p 0.109 per case, 0.016 chained | Yes | -- | Exploratory by protocol; most episodes repeated breaches in active faults; TEST faults have TRAIN counterparts | Order on Online Boutique reverses with the tracker variant | Minor (already scoped) | None beyond wording | No |
| A15 | §2, §4.3 | Thm 1 "adapts the counting argument of ACI ... delay additively" | Literature in `NOVELTY.md` | -- | -- | -- | The bound is a short extension of the online-quantile-tracking argument; selective feedback chosen by the detector's own labels is the only new ingredient | Moderate (novelty framing) **[human]** | Frame the method as an application with a modest extension; the contribution is the pre-registered empirical test and the artifact | No |
| A16 | throughout | Number of exploratory analyses | D3 items 7-14 | -- | -- | Garden of forking paths: eight exploratory analyses on one small testbed | -- | Moderate | Campaign B separates confirmatory (pre-registered) from exploratory analyses explicitly | No |
| A17 | §3 labels; `labels.py` | Labels from measured latencies only | Code review D6; tests | Yes | Definitions consistent with `GUARANTEE.md` | -- | Lead time is capped at `H * 15 s`, so earlier warnings get no credit, and recall depends on the horizon choice | Minor | Sensitivity to horizon reported as unexecuted analysis on Campaign A data (exploratory) | No |
| A18 | App. B D7 | Harness interference documented | `harness_activity.log`, `harness_train.csv` | Yes | -- | TEST, REPLICATION and transfer windows: 0 overlap with logged activity | -- | Minor | Campaign B under the same no-heavy-work rule, logged | No |
| A19 | `paper/pdf/sit-tmlr.pdf` header | -- | The anonymous build prints "Under review as submission to TMLR" (template default); an outside reader took it as a submission status | Yes | -- | -- | Misreading of status if the file is shared before submission | Minor | Stated in `paper/pdf/README.md` and `docs/VENUE.md`: share the preprint; the header does not mean the paper was submitted | No |
| A20 | Abstract, §6-7 | "80,640 requests ... real workload" | Replay of an arrival trace through a local CPU server | Yes | -- | -- | The latencies are testbed measurements, not production latencies; v0.1 says "replay" but a reader can confuse workload provenance with latency provenance | Moderate (framing) | v0.2 labels every dataset as production-measured, production-derived replay or synthetic, and adds measured production latency traces (`docs/DATASETS.md`) | No |
| A21 | `scripts/gpu_experiment/README.md` | A 24 GB GPU at 60% memory runs the 7B model | bf16 weights 14.2 GiB vs. a 14.4 GiB share, no room for KV cache | -- | -- | -- | Would have produced OOM or preemption-dominated measurements | Minor (unexecuted runbook) | Memory rule `engines.fits`; 40 GB minimum for 7B (`docs/GPU_EXPERIMENT.md`) | No |
| A22 | `PROTOCOL_P` section 4; `fi_counts.py` (v0.2) | "Before any TEST-week latency was read" | `fi_counts.py` read the TTFT column of every week before registration, as a time offset and for invalid-value counts | Yes | -- | -- | No latency statistic of TEST weeks was output, but the statement was broader than the facts | Minor (disclosure) | PROTOCOL_P deviation P1; docstring corrected | No |
| A23 | `PROTOCOL_B` section 9 (v0.2) | Pilot decision rule fixed before the pilot was analysed | Commit `0c8fd84` dated 14:36:49, 38 s before the pilot run ended; first pushed at 14:46:34 together with the pilot result | Partly | -- | -- | Server-side evidence shows only that rule and result arrived together; the order rests on local commit times | Minor (provenance) | Stated in `docs/CHANGES_V2.md`; later registrations were pushed before the data they govern was read | No |

## What v0.1 shows, after this audit

- **Supported:** the calibration layer's long-run guarantee is correct, implemented as proved and
  reproducible; carried across runs it held every detector within 2.9 points of a 5% target on
  434 TEST windows of this testbed and within 0.4 points on RCAEval; fixed thresholds missed by up
  to 35 points.
- **Not established:** whether the pre-tail spread adds early warning. The pre-registered test had
  no power to show a gain; the honest v0.1 statement is "no evidence of a gain, and no evidence
  against a moderate one".
- **Not evaluated:** transfer (H4), GPU serving, other engines.

The highest-value correction is therefore more independent breach episodes under a clean,
pre-registered design (Campaign B), followed by tighter theory on when a spread can help at all.
