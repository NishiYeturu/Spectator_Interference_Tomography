# Pre-registered evaluation protocol

**Status: frozen.** Committed before any evaluation run of the testbed campaign (the main
campaign starts after this file is pushed; its runs record the repository commit in
`manifest.json`). Changes after this point are allowed only as dated entries in
`docs/DEVIATIONS.md`. Pilot runs `pilot1`-`pilot5` were used only to size request rates and check
the harness; they are excluded from every analysis.

## 1. Questions and hypotheses

- **H1 — false-alarm control on real traffic.** On test runs, the delayed-feedback tracking
  calibrator (G3) produces a false-alarm rate on normal windows whose deviation from `alpha` is
  within the Theorem 3 bound `(B/eta + H + 1)/K`. Split conformal (G1), PAC (G2) and each
  method's native threshold are reported alongside; no claim is made for them on real traffic.
- **H2 — does the spread add early-warning information?** At matched calibration (G3,
  `alpha = 0.05`), SIT-forecast (level + spread features) detects more eligible test episodes
  early than SIT-level (identical model without spread features).
- **H3 — comparison with classical detectors.** At matched calibration (G3, `alpha = 0.05`), we
  compare SIT-forecast's early recall and lead time with each baseline. This is reported without a
  pre-committed direction.
- **H4 — transfer.** A detector trained on the conversation workload, re-calibrated on one run of
  the code workload, is evaluated on three further code-workload runs (H1-H3 metrics reported).
- **H5 — overhead.** CPU time per window update and state size of the streaming detector.

## 2. Definitions

Windows, breaches, normal / pre-breach / in-breach windows and episodes are exactly as in
`docs/GUARANTEE.md` section 1 and `src/sit/labels.py`.

- **Latency metric:** time to first token (TTFT), measured client-side. Each observation is
  placed in the window containing the moment it became observable: the first-token time, or, for
  requests that never produced a token, send time + 120 s with TTFT = 120 s (the client
  timeout). HTTP errors other than timeouts are excluded from latency windows and counted.
- **Window length** `Δ = 15 s`; **horizon** `H = 4` windows (60 s); **minimum count**
  `n_min = 20`; **episode merge gap** = `H`.
- **Warm-up:** the first 150 s after load start are dropped (servers warm up and no interference
  is scheduled then).
- **SLO threshold** `T`: for the conversation workload, the 90th percentile of window p95 TTFT
  over all post-warm-up windows of the four TRAIN runs; for the code workload, the same rule
  applied to its calibration run `code-01`. Sensitivity: 80th and 95th percentiles.
- **Metrics** (`src/sit/metrics.py`): false-alarm rate on normal windows with a 95% Wilson
  interval; false alarms per hour of normal time; early recall over eligible episodes; lead time
  (onset minus first early alarm); window precision; F1 of early recall and precision; late
  detections.

## 3. Data

### 3.1 CPU testbed (primary real data)

Host: the 2-vCPU cloud VM used for development (no GPU). Server: llama.cpp `llama-server` at the
commit recorded in each manifest, 2 threads, 8 parallel slots, continuous batching, 4096-token
context. Model: SmolLM2-360M-Instruct, Q8_0 GGUF (Apache-2.0; SHA-256 in each manifest).
Workload: request arrivals and token lengths from the public Azure LLM inference traces (2023,
CC-BY-4.0), segment chosen by the run seed, time rescaled to the target rate, lengths divided by
32. Prompts are seeded random token ids, prefix caching off, end-of-sequence ignored.
Interference: a seeded schedule of noisy-neighbor episodes (CPU-compute or memory-bandwidth
type, ramp 0/30/60/90 s, plateau 30-120 s, intensity 0.3-1.0, at least 75 s quiet between
episodes), executed by `scripts/cpu_testbed/interferer.py`, which logs actual start/end times.
Each run lasts 1200 s of load.

| Runs | Trace | Rate (req/s) | Seeds | Split |
|---|---|---|---|---|
| conv-01 … conv-04 | conversation | 3.5 | 1-4 | TRAIN (fit learned models; set `T`) |
| conv-05, conv-06 | conversation | 3.5 | 5-6 | CAL-A (hyperparameter selection) |
| conv-07, conv-08 | conversation | 3.5 | 7-8 | CAL-B (threshold calibration) |
| conv-09 … conv-16 | conversation | 3.5 | 9-16 | TEST |
| code-01 | code | 2.2 | 101 | SHIFT-CAL (set `T`, recalibrate thresholds) |
| code-02 … code-04 | code | 2.2 | 102-104 | SHIFT-TEST |

Runs execute sequentially in the order of this table, so every split is also a split by time.
**Exclusion rule:** a run is excluded if the server crashes or more than 5% of its requests end in
non-timeout errors; excluded runs are listed in `docs/DEVIATIONS.md` and re-run with the same seed.

### 3.2 Public microservice benchmark (secondary real data)

RCAEval RE2 (MIT license; per-request traces and fault-injection times in Online Boutique, Sock
Shop and Train Ticket). Its use is exploratory: the exact windowing and SLO rule for it are fixed
in a dated addendum to this file **before** any detector is run on it.

### 3.3 Synthetic (labeled synthetic; never headline evidence)

`src/sit/synthetic.py`: (a) exchangeable i.i.d. score checks of G1 and G2; (b) drifting streams
for G3; (c) sensitivity sweeps. Reported with the word "synthetic" in every caption.

## 4. Methods and equal tuning budget

All methods share the streaming interface, the same windows and the same calibration code. Each
has at most 8 hyperparameter configurations:

| Method | Grid | Configs |
|---|---|---|
| SIT-forecast (primary) | ridge λ ∈ {0.1, 1, 10, 100} × EWMA λ ∈ {0.3, 0.6} | 8 |
| SIT-level (ablation: no spread) | same as SIT-forecast | 8 |
| SIT-spread (original pre-tail score) | EWMA λ ∈ {0.1, 0.3, 0.6, 1.0} × pair ∈ {(p75, p90), (p50, p90)} | 8 |
| static (p95 level) | none | 1 |
| z-score | window ∈ {4, 8, 16, 32} | 4 |
| EWMA chart | λ ∈ {0.1, 0.2, 0.3, 0.5} | 4 |
| CUSUM | k ∈ {0.25, 0.5, 1.0, 1.5} | 4 |
| Page-Hinkley | δ ∈ {0.05, 0.1, 0.25} × fading ∈ {0.95, 0.99} | 6 |
| Holt | a ∈ {0.2, 0.5} × b ∈ {0.05, 0.1, 0.2, 0.4} | 8 |
| GBT forecaster | depth ∈ {3, 5} × learning rate ∈ {0.05, 0.1} × iterations ∈ {100, 300} | 8 |

**Fitting:** learned models (SIT-forecast, SIT-level, GBT) are fit on TRAIN. Control-chart
baselines take in-control mean and standard deviation from TRAIN normal windows.
**Selection:** for each method, the configuration with the highest early recall on CAL-A at
`alpha = 0.05` (threshold: split conformal on CAL-A normal windows) wins; ties go to the larger
median lead time, then to fewer false alarms. **Calibration:** thresholds of the selected
configuration are calibrated on CAL-B normal windows with four rules: native threshold, split
conformal (G1), PAC with `delta = 0.1` (G2), and tracking (G3, `eta = 0.02 B`, margin 0.5),
which then keeps adapting online during each test run. **No test data are used for any choice.**
`alpha` ∈ {0.01, 0.025, 0.05, 0.1, 0.2}; primary `alpha = 0.05`.
The GBT forecaster is trained with 10 seeds; its metrics are reported as mean and range.

## 5. Statistical analysis

- **Units:** eligible breach episodes of the TEST runs (pooled) for recall and lead time; normal
  windows for false-alarm rates.
- **H1:** realized false-alarm rate with Wilson interval per rule; for tracking, check
  `|FA/K − alpha| ≤ (B/eta + H + 1)/K` with `K` the number of test normal windows. Rolling
  false-alarm rate over time is plotted.
- **H2 (primary test):** exact McNemar test on paired per-episode early detection, SIT-forecast vs
  SIT-level, two-sided, level 0.05. Lead times on episodes both detect: Wilcoxon signed-rank.
- **H3:** the same paired tests for SIT-forecast vs each of the other 8 methods, with Holm
  correction over the 8 comparisons (family-wise 0.05). Effect sizes: difference in early recall
  with 95% cluster-bootstrap intervals (resampling test runs, 2000 resamples, seed 0).
- **Reporting:** every method × rule × `alpha` cell is reported, including results that do not
  favour SIT. Negative and null results go in the main text.
- **Success criteria:** H1 is supported if the tracking bound holds on the TEST and SHIFT-TEST
  runs. H2 is supported if McNemar `p < 0.05` with SIT-forecast detecting more episodes; otherwise
  we report that the spread did not add measurable early-warning value in this setting.

## 6. What is fixed in code

Splits: `scripts/cpu_testbed/run_campaign.py`. Windowing, labels and metrics: `src/sit/`.
Analysis: `experiments/` (written after this protocol, implementing exactly sections 2-5).

---

## Addendum A (2026-11-04) — RCAEval RE2 windowing and splits

Fixed before any detector was run on RCAEval data (only trace schemas and root-span operation
names of two cases were inspected to write this rule).

- **Cases:** RE2 Online Boutique (90) and RE2 Train Ticket (90), the two systems with
  per-request traces. Sock Shop has no traces and is excluded. Each case is one run of about
  24 minutes with one fault (cpu, mem, disk, socket, delay or loss) injected at a logged time
  and left on until the end.
- **Latency:** end-to-end latency of user-facing requests: root spans (no parent) whose operation
  is `frontend` (Online Boutique) or starts with an HTTP method `GET `, `POST `, `PUT ` or
  `DELETE ` (Train Ticket). Each is placed in the window containing its end time.
- **Windows:** `Δ = 15 s`, `H = 4`, `n_min = 20`, merge gap `H`; the first 60 s of each case are
  dropped and a trailing partial window is discarded.
- **SLO threshold:** per system, the 90th percentile of determined-window p95 over all windows of
  its TRAIN cases.
- **Splits (per system):** repetition 1 → TRAIN; repetition 2 → CAL-A if the case's position in
  alphabetical case order is even, otherwise CAL-B; repetition 3 → TEST.
- **Methods, selection, calibration, metrics and tests:** identical to sections 4-5. As a
  secondary, injection-based measure we also report, per test case, whether an alarm occurs after
  the injection and the delay from injection to the first alarm.
