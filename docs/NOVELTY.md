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

## v0.2 re-check (2026-11-04)

Searched again for work since v0.1 on the three ingredients: early warning of tail-latency SLO
breaches in LLM serving, online calibration with delayed feedback, and public production
latency traces. Every entry was opened and its metadata checked on the publisher's page.

**SLO-aware serving acts on predicted latency, but none of it monitors with a calibrated alarm.**
- QUARTZ predicts conservative per-request cost quantiles to route and queue requests for TTFT
  tail SLOs in SGLang (Liu, Zheng, Kong and Zhao, Findings of ACL 2026,
  [2026.findings-acl.1888](https://aclanthology.org/2026.findings-acl.1888/)).
- Cascade schedules requests by an SLO-aware latency budget, the SLO minus the predicted remaining
  service time (Adnan et al. 2026, [arXiv:2608.06557](https://arxiv.org/abs/2608.06557)).
- LatencyPrism is the closest monitoring work. It flags production LLM inference steps whose
  runtime exceeds a control limit around a workload-based prediction, and separates
  workload-driven latency from regressions (Du et al. 2026,
  [arXiv:2601.09258](https://arxiv.org/abs/2601.09258)). It targets per-step decode stalls, not
  window-level tail SLOs. It gives no false-alarm guarantee under delayed labels and no test of
  distribution shape as a leading signal.

**Online calibration under delayed feedback** now has a dedicated analysis of adaptive conformal
inference with delays (El Halabi and Brandt 2026, [arXiv:2609.07251](https://arxiv.org/abs/2609.07251),
already cited). SIT's feedback is selective: the detector's own future labels decide which windows
update the threshold. That remains its only new ingredient; `docs/PROOFS_V2.md` section 8 says
what is established.

**Public production traces with measured latency** are now available. v0.2 uses three of them:
- FreeInference: gateway TTFT of agentic workloads (Nixon et al. 2026,
  [doi:10.5281/zenodo.23903440](https://doi.org/10.5281/zenodo.23903440)).
- BurstGPT: end-to-end latency in its v2.0 release (Wang et al., KDD 2025,
  [doi:10.1145/3711896.3737413](https://doi.org/10.1145/3711896.3737413)).
- GenTD26: diffusion serving (Lin et al., SoCC 2025).

Two further traces were checked; the first is not used:
- ServeGen characterizes 3.54 billion production requests but releases workload shape, not
  latency (Xiang et al. 2025, [arXiv:2505.09999](https://arxiv.org/abs/2505.09999)).
- A one-year serverless trace with request-level TTFT, 6.12 billion requests (Nixon et al.
  2026, [arXiv:2608.13573](https://arxiv.org/abs/2608.13573)) was described here on 2026-11-04 as
  announced but not released. That was wrong by 2026-11-06: the trace is public
  ([dataset](https://huggingface.co/datasets/harvardMadsys/chutes_metadata)), and it is now used
  in the registered study `PROTOCOL_P4.md`.

**Contribution statement for v0.2.** It replaces the v0.1 sentence above.

> A pre-registered test, on a controlled testbed and on three public production latency traces,
> of whether the shape of the latency distribution (the p90-p75 spread) gives earlier warning of
> p95 SLO breaches than the p95 level. On 107 production TTFT episodes there is no detectable
> gain: the registered bound of 9.6 points assumes independent episodes and widens to about
> 12 points when their clustering by day is allowed for. The coding-agent study registers that
> dependence in its decision rule and tests the original 15-second windows. A plain p95
> threshold does as well as learned forecasters. The test comes with conditions under which a
> spread can carry information the p95 lacks at all (a degradation the p95 does not register)
> and the window sizes needed to use it. It also comes with a delayed-feedback calibration layer
> whose long-run false-alarm bound is re-derived, sharpened and shown to bite only on streams
> with thousands of normal windows. Production shift pushed non-adaptive thresholds to 68% false
> alarms at a 5% target. The artifact is open: a streaming library, adapters, benchmarks and fault
> injection.

**[human]** An independent reviewer should repeat this search before submission. The field
moves monthly, and an AI-run search is not a systematic review.
