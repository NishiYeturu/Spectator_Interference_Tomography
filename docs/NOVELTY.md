# Novelty gate (Phase 0)

Literature search run 2026-11-03/04: about 70 live web searches and 30 field-restricted arXiv
API queries across conformal prediction, anomaly and change detection, tail-latency and
SLO-violation prediction, interference in shared servers, and LLM serving. Every cited item was
verified live; `paper/references.bib` holds 192 verified entries and `make verify-refs`
re-checks every DOI and arXiv ID (`docs/REFCHECK.md`: 168 pass automatically, 24 URL-only
entries were checked by fetching the page).

## Verdict: proceed, with a narrowed claim

No prior work combines (i) the shape of the per-window latency distribution, in particular the
inter-quantile spread, as a *lead* indicator of a p95 SLO breach, (ii) a statistically controlled
false-alarm rate for the early-warning alarm, and (iii) shared LLM inference under noisy-neighbor
interference. Each ingredient has close neighbours, so the contribution is the combination, the
system design, and the evidence, **not new conformal theory**.

## Closest work and the gap

| Work | What it does | Gap relative to SIT |
|---|---|---|
| LatencyPrism `du2026latencyprism` | Production LLM-inference latency alerting: GBDT latency model plus a 3-sigma chart on residuals | Alerts as anomalies occur, no lead-time forecast of a breach, no spread features, false-alarm rate only measured |
| CoTail `cheng2026cotail` | Measures CPU co-location interference on LLM serving via P95/P99 tail amplification | Offline diagnosis, no online warning, no false-alarm control |
| Darzi et al. `darzi2025predictable` | Noisy-neighbor control for shared-GPU LLM serving | Reactive trigger after p99 crosses a threshold; heuristic false-alarm suppression |
| FIRM `qiu2020firm` | Uses p99/p50 per instance as a feature to localise SLO violations | Shape ratio used for localisation after the fact, not as a lead indicator; thresholds tuned empirically |
| Seer `gan2019seer`, Sinan `zhang2021sinan` | Predict QoS violations ahead of time in microservices with deep learning | Heavy learned models on traces and counters; no calibrated alarm; not LLM serving |
| PREPARE `tan2012prepare`, UBL `dean2012ubl`, `gu2009online` | Anomaly prediction with lead time from system metrics | Empirically tuned thresholds, no spread precursor, no guarantee |
| Lindon et al. `lindon2022rapid` | Sequential tests on latency with strictly controlled false detections | Canary-vs-baseline regression detection, not breach warning in one live service |
| BACC `liu2026bacc` | ACI-calibrated workload forecasts pacing an SLO violation budget in autoscaling | A provisioning controller, not an alarm; no false-alarm guarantee |
| Adaptive conformal anomaly detection `martinez2026adaptivecad`, WATCH `prinster2025watch`, ICAD `laxhammar2015icad`, conformal outlier tests `bates2023outliers` | Conformal false-alarm or FDR control for generic monitoring | Not applied to latency SLOs, LLM serving or interference; no spread precursors |
| Delayed-feedback ACI `elhalabi2026delayedaci`, multi-step ACI `szabadvary2024multistep` | Long-run coverage bounds for adaptive conformal inference with delayed feedback | **Prior theory.** Our G3 is an adaptation of this to a one-sided alarm threshold updated only on windows later revealed as breach-free; we cite it and do not claim the delayed-feedback result |
| Early-warning signals of critical transitions `scheffer2009early` | Rising variance and skew before regime shifts | Conceptual support for "the distribution widens first", not a monitor |
| Survey `yu2026tracingslo` | 2026 review of SLO-violation prediction | States calibration and uncertainty quantification are under-addressed, and conformal methods are rarely applied, in this area |

## The contribution claim (one sentence)

SIT is an observe-only early-warning monitor for p95 latency SLO breaches in shared LLM serving
that forecasts breaches from causal level and inter-quantile-spread features of the per-window
latency distribution and calibrates its alarm threshold with delayed-feedback threshold tracking,
so its long-run false-alarm rate on breach-free windows is provably controlled under arbitrary
drift; we test it against seven classical detectors at matched false-alarm rates on real LLM
serving under scheduled noisy-neighbor interference and on a public microservice fault benchmark.

## What we explicitly do not claim

- That conformal false-alarm control, training-conditional thresholds, or delayed-feedback
  adaptive conformal inference are new: they are cited (`vovk2005alrw`, `bates2023outliers`,
  `vovk2012conditional`, `tong2018npumbrella`, `gibbs2021aci`, `angelopoulos2023pid`,
  `elhalabi2026delayedaci`, `szabadvary2024multistep`).
- That SIT is the first early-warning system for SLO violations (Seer, Sinan and the anomaly
  prediction line predate it), or the first latency alerting for LLM serving (LatencyPrism).
- That the spread is a better precursor than the p95 level. This is an empirical question (H2 in
  `docs/PROTOCOL.md`), answered by the evaluation whichever way it comes out.

## Re-check before submission

Semantic Scholar and OpenAlex were rate-limited during the search. Re-run the arXiv queries listed
in the research notes and a Semantic Scholar search for "conformal SLO alarm", "tail latency early
warning" and "LLM serving interference monitoring" within a month of submitting.
