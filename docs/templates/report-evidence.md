Numbers are generated (`python -m experiments.fill_docs`); the paper's results section has the
full statements with intervals, and `paper/CLAIMS.md` traces each to its file.

- **The campaign ran as planned after two restarts.** {TBNumRuns} runs, {TBNumRequests} requests,
  {TBNumTimeouts} client timeouts, {TBNumErrors} errors, {TBNumInjected} injected episodes. SLO from
  the pre-registered rule: {TBSLOconv} s (main runs); without the TRAIN windows disturbed by build
  activity it would have been {TBSLOHarnessFree} s (deviation D7).
- **H1 is supported.** The bound of Theorem 1 held in every tracking cell on every dataset. With
  the tracker carried across test runs, every detector's realized false-alarm rate stayed within
  {TBConvChainMaxDevAll} percentage points of target on the testbed's TEST runs and within
  {RCOBChainMaxDevAll} and {RCTTChainMaxDevAll} points on the two RCAEval applications, at all five
  targets. Thresholds fixed after calibration (split conformal) realized {TBConvSplitFAMin}-{TBConvSplitFAMax}%
  on the testbed and {RCOBSplitFAMin}-{RCOBSplitFAMax}% and {RCTTSplitFAMin}-{RCTTSplitFAMax}% on RCAEval
  for a 5% target.
- **H2 is not supported.** SIT-forecast against SIT-level on the testbed's TEST episodes: exact
  McNemar p = {TBConvTrackVsSITLevelP}; on RCAEval the two made identical decisions on all
  {RCOBEligible} + {RCTTEligible} eligible episodes, and their AUROC differed by
  {RCOBSITLevelAUROCDiff} and {RCTTSITLevelAUROCDiff}.
- **H3.** At matched calibration the static p95 threshold matched or beat the learned forecasters
  (RCAEval Train Ticket: {RCTTStaticTrackRecall}% against {RCTTSITForecastTrackRecall}% early
  recall; chained tracker, Holm-corrected p = {RCTTChainVsStaticPHolm}).
- **H4 (transfer) and the replication set**: see the paper's results section.
- **H5.** {OverheadSITus} µs per window update and {OverheadSITbytes} bytes of state per stream.
