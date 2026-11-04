Numbers are generated (`python -m experiments.fill_docs`); the paper's results section has the
full statements with intervals, and `paper/CLAIMS.md` traces each to its file.

- **The campaign ran as planned after two restarts.** {TBNumRuns} runs, {TBNumRequests} requests,
  {TBNumTimeouts} client timeouts, {TBNumErrors} errors, {TBNumInjected} injected episodes. SLO from
  the pre-registered rule: {TBSLOconv} s (main runs); without every TRAIN window that overlaps
  logged build activity it would have been {TBSLOHarnessFree} s, without only those outside
  injected episodes {TBSLOHarnessFreeOutside} s (deviation D7).
- **H1 is supported**, as it must be: the bound of Theorem 1 holds by construction and held in
  every tracking cell. The informative part is how close the realized rates came: with the
  tracker carried across test runs, all ten detectors stayed between {TBConvChainFAMin}% and
  {TBConvChainFAMax}% at a 5% target on the testbed (within {TBConvChainMaxDevAll} points at every level),
  and within {RCOBChainMaxDevAll} and {RCTTChainMaxDevAll} points on the two RCAEval applications.
  Thresholds fixed after calibration realized {TBConvSplitFAMin}-{TBConvSplitFAMax}% (split conformal) on
  the testbed, and tracking restarted at every run {TBConvTrackFAMin}-{TBConvTrackFAMax}%.
- **H2 is not supported, and the testbed could not have supported it.** At the pre-registered SLO
  the testbed's TEST runs hold {TBConvEligible} eligible episodes, and SIT-forecast and SIT-level
  both warned for all of them (exact McNemar p = {TBConvTrackVsSITLevelP}; a discordant share up to
  {TBConvTrackVsSITLevelDiscordHi}% remains possible); the CAL-A runs held no eligible episode, so
  hyperparameter selection fell back to grid order (deviation D3, item 13). They differed on
  {TBSLOEightyTrackVsSITLevelOnlyRef}+{TBSLOEightyTrackVsSITLevelOnlyOther} of {TBSLOEightyEligible}
  episodes at the 80th-percentile SLO and {TBSLOHarnessFreeTrackVsSITLevelOnlyRef}+{TBSLOHarnessFreeTrackVsSITLevelOnlyOther}
  of {TBSLOHarnessFreeEligible} at the harness-free SLO, and on none of the {RCTrackVsSITLevelEpisodes}
  RCAEval episodes (per-case tracking).
- **H3.** Under per-run tracking the static p95 threshold was never more than
  {TBSLOStaticMaxGapTrack} episode behind the best testbed detector at any SLO threshold
  ({TBSLOEightyChainStaticGap} behind chained at the 80th percentile); on RCAEval Train Ticket it
  warned early for {RCTTStaticTrackRecall}% against {RCTTSITForecastTrackRecall}% for SIT-forecast
  (Holm-corrected p = {RCTTTrackVsStaticPHolm} per case, {RCTTChainVsStaticPHolm} chained, the
  secondary rule).
- **H4 could not be evaluated for recall.** The transfer runs set the SLO at {TBSLOshift} s and their
  three test runs hold {TBShiftEpisodes} breach episode and no eligible one; the chained tracker
  realized {TBShiftChainFAMin}-{TBShiftChainFAMax}% false alarms on their {TBShiftNormal} normal windows.
- **The replication set** (eight held-out runs, evaluated once with the TEST analysis's
  detectors and calibration) held {TBRepEligible} eligible breach episode; the chained tracker
  realized {TBRepChainFAMin}-{TBRepChainFAMax}% false alarms at a 5% target (within
  {TBRepChainMaxDevAll} points at every level). Pooled with TEST, none of the {TBPoolEligible}
  eligible episodes was discordant, and SIT-forecast warned later than SIT-level on
  {TBPoolTrackVsSITLevelLeadLater} of them and earlier on {TBPoolTrackVsSITLevelLeadEarlier}.
- **H5.** {OverheadSITus} µs per window update and {OverheadSITbytes} bytes of state per stream.
