# Results of the v0.2 extension

Each section names its dataset's evidence class (`docs/DATASETS.md`) and the protocol that fixed
its analysis. Every number is computed by the cited script from committed outputs. The v0.1
results (Campaign A, RCAEval) are unchanged and are not repeated here.

## 1. FreeInference Agentic Trace: production-measured TTFT (`PROTOCOL_P.md`, registered)

TEST weeks 13-16 (2026-08-09 to 09-05) were read once, at commit `5241b58`
(`results/production/freeinference/TEST_READ.txt`). A second run reproduced every output file
byte for byte. 300 s windows, H = 4 (20-minute horizon), n_min = 20, one run per UTC day.

| Stratum | TEST days | Determined windows | Requests | SLO (TRAIN rule) | Normal windows | Eligible episodes |
|---|---|---|---|---|---|---|
| deepseek-v4-flash / A | 28 | 6,282 | 417,294 | 47.9 s | 3,469 | 102 |
| glm-5.1 / B | 10 | 227 | 15,675 | 23.9 s | 14 | 2 |
| glm-5.2 / B | 27 | 1,049 | 60,918 | 30.4 s | 120 | 2 |
| minimax-m3 / C | 27 | 415 | 25,548 | 12.5 s | 14 | 1 |

**HP2 (primary): the spread adds no practically meaningful early warning.** On the 107 eligible
episodes pooled across strata, with per-run tracking at alpha = 0.05:

- SIT-forecast detected 24 episodes early, SIT-level 20. Five were detected only by SIT-forecast
  and one only by SIT-level. Early recall was 22.4% against 18.7%; exact McNemar p = 0.22.
- **Co-primary equivalence:** the one-sided 95% upper bound on P(only SIT-forecast) is
  **9.6 points**, below the registered 10-point margin. The recall gain is at most this, so a gain
  of 10 points or more is excluded at the 5% level.
- Day-cluster bootstrap of the recall difference: +3.7 points, 95% interval [-1.4, +10.3].
- First episode per day only (22 episodes): 1 against 0; the bound is 19.8 points, not informative.
- Per stratum, only deepseek-v4-flash / A is informative (102 episodes, bound 8.7 points). The
  other three hold one or two eligible episodes each.

**HP2-lead.** On the 19 episodes both detected, the median lead difference is 0 s (Wilcoxon p = 1).

**HP3 (secondary).** Against SIT-forecast at 22.4% early recall:

| Detector | Early recall | Difference (day bootstrap 95% CI) | McNemar p (Holm) |
|---|---|---|---|
| Static p95 threshold | 24.3% | -1.9 [-12.5, +10.0] | 1.0 |
| GBT forecaster | 18.7% | +3.7 [-8.4, +18.6] | 1.0 |
| EWMA chart | 15.9% | +6.5 [-2.2, +15.7] | 0.47 |
| z-score | 11.2% | +11.2 [+4.3, +19.5] | 0.14 |
| Page-Hinkley | 9.3% | +13.1 [+4.1, +23.1] | 0.015 |
| Holt forecaster | 9.3% | +13.1 [+4.4, +21.9] | 0.009 |
| SIT-spread (spread alone) | 6.5% | +15.9 [+6.2, +27.1] | 0.004 |
| CUSUM | 2.8% | +19.6 [+9.2, +31.4] | < 0.001 |

Threshold-free AUROC of pre-breach against normal windows in deepseek-v4-flash / A (708 against
3,469): SIT-forecast 0.730, SIT-level 0.729, SIT-spread 0.717, static p95 0.669.

**The simple p95 threshold is as good as the learned forecasters here.** With the chained tracker
holding every detector between 4.4% (CUSUM) and 5.0% false alarms in deepseek-v4-flash / A, the
static p95 rule detected 33 of 102 episodes early, SIT-level 23 and SIT-forecast 20. The likely explanation: production
TTFT breaches arrive as excursions of the p95 itself, which the current window's p95 shows
directly, while the forecasters smooth with an EWMA and were trained on ten sparse TRAIN days.
The spread alone is the weakest signal (6.5%), in line with the theory of section 4. This is a
description of what was observed, not a causal account.

**HP1 is not supported as registered: calibration held only where the bound bites.** HP1 asked
for every detector within 3 points of every alpha in each stratum. Chained tracking kept all ten
detectors within 0.68 points of every target alpha (0.01-0.2) in deepseek-v4-flash / A, on 3,469
normal TEST windows, where the Theorem 1 bound is 1.6 points. In the three sparse strata, with
14, 120 and 14 normal windows, the largest errors were 44, 11 and 35 points. The bound is
vacuous at 14 normal windows (393 points) and weak at 120 (45.8 points), so these errors do not
contradict it; HP1 fails in those three strata.
The fixed thresholds show why tracking matters under this shift. At alpha = 0.05 in
deepseek-v4-flash / A, the split-conformal thresholds from CAL-B gave 0.1-3.3% false alarms in
TEST, PAC 0.1-2.6%, and native thresholds 0-16%. Between CAL-B and TEST, daily traffic doubled
and windows held more requests, so their p95 was less noisy.

**Sensitivity (registered).** SIT-forecast is ahead of SIT-level in every run, by a few points,
never significantly:

| Run | Eligible episodes | Only SIT-forecast / only SIT-level | McNemar p | Recall SIT-forecast / SIT-level | Upper bound |
|---|---|---|---|---|---|
| Primary (300 s, q0.9) | 107 | 5 / 1 | 0.22 | 22.4% / 18.7% | 9.6 (shown) |
| 900 s windows | 56 | 3 / 1 | 0.63 | 10.7% / 7.1% | 13.3 |
| SLO quantile 0.8 | 163 | 8 / 2 | 0.11 | 22.1% / 18.4% | 8.7 (shown) |
| SLO quantile 0.95 | 71 | 6 / 2 | 0.29 | 29.6% / 23.9% | 16.0 |

At quantile 0.8, minimax-m3 / C had no normal CAL-B window and was not evaluable.

## 2. BurstGPT: production-measured end-to-end latency (`PROTOCOL_P2.md`, registered)

TEST days 77-109 were read once, at commit `29902ec`. These are end-to-end latencies, not TTFT.

- **HP2: underpowered, as registered.** 24 eligible episodes were pooled (1 in ChatGPT / API
  log, 23 in GPT-4 / API log). That is fewer than the 29 the equivalence margin needs.
  SIT-forecast detected 5 episodes early, SIT-level 8; three episodes were detected only by
  SIT-level and none only by SIT-forecast (McNemar p = 0.25). The bound is 11.7 points.
  Sensitivity runs: 60 s windows (18 episodes, 0 against 0) and SLO quantile 0.8 (36 episodes,
  2 against 5) agree in direction.
- **HP1 holds.** Chained tracking kept every detector within 0.67 points (ChatGPT, 2,364 normal
  windows) and 1.57 points (GPT-4, 1,792) of every alpha. The fixed thresholds failed under the
  CAL-B to TEST shift (CAL-B held a quarter of TRAIN's daily determined windows for ChatGPT and a
  sixth for GPT-4). For GPT-4 at
  alpha = 0.05, split-conformal thresholds gave 45% (SIT-forecast), 62% (SIT-level) and 68%
  (static p95) false alarms; PAC thresholds gave 0%, detecting nothing.
- AUROC in GPT-4 / API log (159 pre-breach against 1,792 normal windows): SIT-forecast 0.834,
  SIT-level 0.831, SIT-spread 0.816, static p95 0.803.

## 3. GenTD26: diffusion-model serving, exploratory (`experiments/production/gentd26.py`)

Image generation, not LLM serving; about 23 hours of container metrics; nothing here is
confirmatory.

- **Alignment.** The container files share an anonymized clock (57 s scrapes) and container ids.
  The user-side request trace shares neither and cannot be joined to telemetry.
- **Distribution shapes differ by stage.** Model-loading latency is far wider than steady-state
  inference: p95/p50 4.7 against 2.3, and (p90-p75)/p50 1.57 against 0.30. End-to-end latency,
  which includes loading, sits between (2.3 and 0.48). Cold starts produce a different shape
  from steady-state slowdowns.
- **Event study** (14 breach onsets of the end-to-end p95, 300 s windows, SLO 68.8 s by the
  rule on the first 60% of windows). The p95 itself exceeded its normal 95th percentile within
  the four windows before onset in 8 of 14 onsets, and the spread in 8 of 14. GPU memory in use
  did so in 10 of 14. Queue time, queue size, GPU duty cycle, QPS and memory did so in none.
  These are lagged correlations; they do not show that memory pressure caused the breaches.
- **RQ4 (telemetry beyond latency) is not answerable here**: the held-out 40% of the day holds 14
  usable windows (AUROC 0.60 latency-only, 0.63 with telemetry, 0.69 telemetry only). The
  user-side trace is too sparse for calibration (5 normal TEST windows at 1 h).

## 4. Theory (`docs/PROOFS_V2.md`, `experiments/mixture.py`)

- Theorem 1 re-derived from the code; tighter constant `(H+1) max(alpha, 1-alpha)`; variable and
  out-of-order delays; the `B/eta` term attained; a localized bound over any block of updates;
  adaptation is asymmetric (at least 1,000 updates to move the threshold down across its range,
  52.6 to move it up); a run of false alarms on normal windows lasts at most 57 windows and a
  silence on normal windows at most 1,100 (both attained; windows that give no feedback are not
  covered, so neither holds on streams with frequent undetermined windows). With the implemented
  start the constant is 42.25 rather than 54.75. All are checked by property-based adversarial
  tests, one of them through the streaming detector itself.
- **When can the spread lead?** With exact quantiles, a spread adds information only along a
  degradation the p95 does not register. A slow subpopulation holding the p95
  (0.05 < pi < 0.10) hides a stretch of the fast body from it exactly when the classes do not
  overlap; with overlapping classes the p95 rises too (0.6% while the spread rises 23%), and the
  spread's lead is one of sensitivity. In finite windows, at 50 requests per window, the p95
  crosses its own threshold first in 80% of such simulated ramps; the spread does so in most
  ramps only at about 1,000 requests per window, and at 50-200 requests it crosses first about
  as often under tail growth, where it has no advantage. The production windows here hold 20 to
  about 150 requests.

## 5. Cross-dataset summary

| Dataset | Source | Workload | Latency | Metric | Requests | Coverage | Eligible TEST episodes | SLO | Calibration (chained, alpha 0.05) | Early warning (spread vs level) | Main limitations |
|---|---|---|---|---|---|---|---|---|---|---|---|
| CPU testbed A (v0.1) | This project | LLM, Azure 2023 arrivals replayed | Testbed | TTFT | 80,640 | 28 runs x 20 min | 6 | 13.49 s (rule) | 10 detectors 5.1-7.6% | No difference (underpowered) | Tiny model, CPU, few episodes |
| CPU testbed B | This project | Same, denser interference | Testbed | TTFT | 69,000 planned | 23 runs | (running) | rule | (running) | (running) | CPU testbed |
| FreeInference | Research gateway (Nixon et al.; HarvardMadSys) | Agentic coding LLM requests | **Production** | TTFT | 1,222,199 | 16 weeks | 107 | 12.5-47.9 s per stratum | 4.4-5.0% in the dense stratum; vacuous or weak bound in sparse ones | Gain at most 9.6 points (equivalence shown); static p95 as good | Completed requests only; filtered sessions; anonymized providers; 300 s windows |
| BurstGPT | LLM service logs (Wang et al.; HPMLL) | ChatGPT / GPT-4 API | **Production** | End to end, 1 s resolution | 5,344,021 (file 3) | 110 days | 24 | 33-44 s | 4.1-6.4% | Underpowered; level ahead | Length-driven latency; integer seconds; low CAL traffic |
| GenTD26 | Production cluster trace (Lin et al.; cluster-data repository) | Diffusion image serving | **Production**, anonymized | End to end, inference, loading, queue | 34,421 container samples | 23 h | -- (exploratory) | 68.8 s | -- | Not evaluable | Container samples, not requests; one day |
| RCAEval RE2 (v0.1) | Benchmark (Pham et al.) | Microservices with injected faults | Testbed | End to end | per case | OB and TT cases | per system | rule | within 0.4 points | Exploratory | Fault benchmark, not SLO labels |
| GPU study | Specified | vLLM, SGLang, two models | -- | -- | -- | -- | not executed | -- | -- | -- | No GPU run exists |

Requests for Campaign B: 23 runs x 1,200 s x 2.5 requests/s = 69,000 planned.
