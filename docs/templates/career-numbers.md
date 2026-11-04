## Numbers you can quote

Generated from `results/summary/numbers.csv` by `python -m experiments.fill_docs`; each has the
script and file behind it in `paper/CLAIMS.md`.

- **Scale.** {TBNumRuns} testbed runs of 20 minutes ({TBNumRequests} LLM requests, {TBNumInjected}
  injected interference episodes) plus {RCOBCases} + {RCTTCases} public benchmark cases; ten
  detectors, five calibration rules, five false-alarm targets, every cell reported.
- **Calibration that holds on real traffic.** Carried across a benchmark's test cases
  ({RCOBChainK} and {RCTTChainK} breach-free windows), the delayed-feedback tracker kept every
  detector's realized false-alarm rate within {RCOBChainMaxDevAll} and {RCTTChainMaxDevAll}
  percentage points of its target, at every target; thresholds fixed after calibration landed
  anywhere from {RCOBSplitFAMin}% to {RCOBSplitFAMax}% for a 5% target, and default thresholds from
  {RCOBNativeFAMin}% to {RCOBNativeFAMax}%.
- **The hypothesis that failed.** The pre-tail spread changed no early-warning decision on any of
  the {RCOBEligible} + {RCTTEligible} eligible benchmark episodes under per-case tracking (a
  discordant share above {RCTrackVsSITLevelDiscordHi}% is ruled out at 95%); threshold-free AUROC difference
  {RCOBSITLevelAUROCDiff} [{RCOBSITLevelAUROCDiffLo}, {RCOBSITLevelAUROCDiffHi}] and
  {RCTTSITLevelAUROCDiff} [{RCTTSITLevelAUROCDiffLo}, {RCTTSITLevelAUROCDiffHi}].
- **Why the shape adds little.** For proportional slowdowns the p95 has
  {EffSNRRatioMin}-{EffSNRRatioMax} times the signal-to-noise ratio of the spread, so the spread
  needs {EffSampleRatioMin}-{EffSampleRatioMax} times as many requests per window (Bahadur
  representation; {EffNumModels} latency models); on the testbed the p95 itself became unusual
  inside the warning window before the breaches that followed an injection.
- **The strong simple baseline.** Under the same 5% false-alarm target and per-run tracking, a
  threshold on the window's own p95 was never more than {TBSLOStaticMaxGapTrack} episode behind the
  best detector on the testbed, and it warned early for {RCTTStaticTrackRecall}% of Train Ticket
  episodes against {RCTTSITForecastTrackRecall}% for the ridge forecaster.
- **Cost.** {OverheadSITus} microseconds per window update and {OverheadSITbytes} bytes of state
  per stream.

## Resume bullets

Pick the one that matches the role; keep the numbers exactly as written.

- **Software engineering.** Built an open LLM-serving testbed (llama.cpp, open-loop replay of a
  production trace, seeded noisy-neighbor contention, 1 Hz telemetry) and a streaming
  early-warning monitor in Python with constant memory per stream ({OverheadSITus} µs per
  update); ran a {TBNumRuns}-run, {TBNumRequests}-request pre-registered campaign with a
  reproducible pipeline that regenerates every number in the paper.
- **Machine learning.** Designed a delayed-feedback conformal calibration layer with a
  distribution-free false-alarm guarantee and showed, in a pre-registered comparison of ten
  detectors under the same calibration, that carried across runs it held every detector at
  {TBConvChainFAMin}-{TBConvChainFAMax}% false alarms for a 5% target on real LLM traffic while thresholds
  fixed after calibration reached {TBConvSplitFAMax}%; reported the headline hypothesis as
  unsupported.
- **Quantitative research.** Tested whether distribution shape predicts tail-latency breaches,
  with exact McNemar tests, Holm correction, Clopper-Pearson bounds and a cluster bootstrap; found
  no added signal, stated how large an effect the data could still hide, and showed with an
  asymptotic efficiency argument why proportional slowdowns leave the shape statistic little to
  add ({EffSampleRatioMin}-{EffSampleRatioMax}x sample cost).
- **Finance-facing.** Calibrated alarm thresholds so that the realized alarm rate matches a
  chosen target on non-stationary data (the requirement a risk limit's exceedance rate faces in
  backtesting); the realized rate stayed within {TBConvChainMaxDevAll} points of target where
  thresholds fixed after calibration missed it by up to {TBConvSplitMaxDevAll}.

## Blurb (two sentences)

SIT asks whether a server's latency distribution widens before its tail breaks a service-level
objective, and answers with a pre-registered experiment on a real LLM-serving testbed and a
public benchmark. The widening did not measurably help, but the calibration layer did: carried
across runs, it held false-alarm rates within {TBConvChainMaxDevAll} points of target on real LLM
traffic, where thresholds fixed after calibration missed by up to {TBConvSplitMaxDevAll}.

## 60-second pitch

"LLM services promise latency targets, and on shared machines neighbors break those promises
without warning. A popular idea says you can see it coming: the latency distribution should
widen before the tail crosses the line. I tested that properly. I built a real serving testbed
with controlled interference, wrote down the hypotheses and tests before running anything, and
compared ten detectors at the same false-alarm rate, which needed a new calibration layer with a
guarantee that holds on any data. The result: in this setting the widening added nothing
measurable, because the p95 itself rose inside the warning window, and a short efficiency
argument shows why shape adds little under proportional slowdowns. What does work is the
calibration: it kept false alarms within {RCOBChainMaxDevAll} percentage points of target on a
public benchmark, where the detectors' default thresholds landed anywhere between
{RCOBNativeFAMin} and {RCOBNativeFAMax} percent false alarms. Everything, including the
failed hypothesis, is reproducible from the repository."

## LinkedIn post

I spent the last stretch testing a common intuition about tail latency: that a service's latency
distribution widens before its 95th percentile breaks the objective, so you can warn early.

What I did:
- built an LLM-serving testbed with injected noisy-neighbor contention ({TBNumRuns} runs,
  {TBNumRequests} requests) and used a public microservice benchmark as a second check;
- pre-registered the hypotheses, splits and statistical tests before running anything;
- compared ten detectors under the same false-alarm target, using a delayed-feedback
  calibration layer whose long-run false-alarm rate is guaranteed for any data sequence.

What I found: in this setting the widening added no measurable early warning (the p95 itself rose
inside the warning window, and under proportional slowdowns adding the spread to the p95 gains at
most {EffGainMax}% in effective sample size), a calibrated threshold on the p95 itself is a strong
baseline, and calibration is what makes alarm rates predictable. The test had few breach
episodes, so it cannot rule out a moderate effect.

Paper and code: [link once public]. Joint work with Sreenishanth Yeturu.
