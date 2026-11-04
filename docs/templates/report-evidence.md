Numbers are generated (`python -m experiments.fill_docs`); the paper's results section has the
full statements with intervals, and `paper/CLAIMS.md` traces each to its file.

- **The campaign ran as planned after two restarts.** {TBNumRuns} runs, {TBNumRequests} requests,
  {TBNumTimeouts} client timeouts, {TBNumErrors} errors, {TBNumInjected} injected episodes. SLO from
  the pre-registered rule: {TBSLOconv} s (main runs); without the TRAIN windows disturbed by build
  activity it would have been {TBSLOHarnessFree} s (deviation D7).
- **H1 is supported**, as it must be: the bound of Theorem 1 holds by construction and held in
  every tracking cell. The informative part is how close the realized rates came: with the
  tracker carried across test runs, all ten detectors stayed between {TBConvChainFAMin}% and
  {TBConvChainFAMax}% at a 5% target on the testbed (within {TBConvChainMaxDevAll} points at every level),
  and within {RCOBChainMaxDevAll} and {RCTTChainMaxDevAll} points on the two RCAEval applications.
  Thresholds fixed after calibration realized {TBConvSplitFAMin}-{TBConvSplitFAMax}% (split conformal) on
  the testbed, and tracking restarted at every run {TBConvTrackFAMin}-{TBConvTrackFAMax}%.
- **H2 is not supported**, with limited power. At the pre-registered SLO the testbed's TEST runs
  hold {TBConvEligible} eligible episodes, and SIT-forecast and SIT-level both warned for all of them
  (exact McNemar p = {TBConvTrackVsSITLevelP}); they differed on {TBSLOEightyTrackVsSITLevelOnlyRef}+{TBSLOEightyTrackVsSITLevelOnlyOther}
  of {TBSLOEightyEligible} episodes at the 80th-percentile SLO and {TBSLOHarnessFreeTrackVsSITLevelOnlyRef}+{TBSLOHarnessFreeTrackVsSITLevelOnlyOther} of
  {TBSLOHarnessFreeEligible} at the harness-free SLO, and on none of the {RCTrackVsSITLevelEpisodes} RCAEval
  episodes (per-case tracking).
- **H3.** The static p95 threshold was within one episode of the best detector in every testbed
  setting; on RCAEval Train Ticket it warned early for {RCTTStaticTrackRecall}% against
  {RCTTSITForecastTrackRecall}% for SIT-forecast (Holm-corrected p = {RCTTTrackVsStaticPHolm} per case,
  {RCTTChainVsStaticPHolm} chained, the secondary rule).
- **H4 could not be evaluated for recall.** The transfer runs set the SLO at {TBSLOshift} s and their
  three test runs hold {TBShiftEpisodes} breach episode and no eligible one; the chained tracker
  realized {TBShiftChainFAMin}-{TBShiftChainFAMax}% false alarms on their {TBShiftNormal} normal windows.
- **The replication set**: see the paper's results section.
- **H5.** {OverheadSITus} µs per window update and {OverheadSITbytes} bytes of state per stream.
