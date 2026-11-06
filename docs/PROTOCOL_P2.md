# Protocol P2: BurstGPT, measured end-to-end latency (v0.2 extension)

A second production-trace study under the same design as `docs/PROTOCOL_P.md`, registered
separately and later. The commit that adds this file is its registration. Before that commit the
schema and the traffic of all 110 days (submission times) were inspected, and latency only for
the development days 0-76; the TEST days (77-109) were not read for latency. [Correction, 2026-11-05:
not literally true; see deviation Q2.]

## 1. Questions

RQ1 and RQ2 of `PROTOCOL_P.md`, on **end-to-end latency** (submission to complete response) of a
production LLM service. Every result is labelled end-to-end; none is TTFT evidence.

## 2. Data

**BurstGPT** (Wang et al., KDD 2025; CC BY 4.0), GitHub release `v2.0` of `HPMLL/BurstGPT`,
file `BurstGPT_3.csv` (SHA-256 in `data/production/burstgpt/files.sha256`). Files 1 and 2 of the
release carry no `Elapsed time` and are not used here.

- 5,344,021 requests over 110 consecutive days: ChatGPT 4,553,782 and GPT-4 790,239; API log
  5,110,404 and conversation log 233,617. Timestamps are monotone, in seconds from the trace's day
  0, "calibrated to local time".
- `Elapsed time` is in whole seconds, from submission to the complete final response, "not the
  same as TTFT". It is never missing or negative. 2,794,838 of the 4,956,058 successful requests
  record 0 s; their median response is 10 tokens, against 88 for the others, so these are
  sub-second responses truncated to 0, not missing values.
- 387,963 requests have zero response tokens, the trace's failures: status `error`, no latency.
- Session IDs exist only for conversation logs; API-log requests carry none.
- End-to-end latency grows with response length (median 58 output tokens per second among
  requests with positive elapsed time). A window's p95 therefore mixes service speed with how
  many long responses it holds; no result here separates the two.

## 3. Design choices made on development data

1. **Window width 300 s** (as in P); **60 s** as the registered sensitivity analysis.
2. **Splits by trace day of submission:** TRAIN days 0-54, CAL-A 55-65, CAL-B 66-76,
   TEST 77-109. The boundaries were fixed in `experiments/production/burstgpt.py` before the
   development summary was first computed. Neither the boundaries nor that summary was committed
   separately: both were written in the same working session, and this paragraph is the only
   record. Runs are trace days by completion time. A request completing after midnight stays in
   the split of its submission day.
3. **Strata** by the traffic rule of P (at 300 s: at least 200 determined TRAIN windows, 50 CAL-A,
   50 CAL-B and 200 TEST windows by submission counts). Two qualify:

   | Stratum | Dev requests | Determined TRAIN / CAL-A / CAL-B | Dev episodes (eligible) TRAIN / CAL-A / CAL-B | TEST determined (counts) | SLO (TRAIN rule) |
   |---|---|---|---|---|---|
   | ChatGPT / API log | 2,960,914 (+304,581 failed) | 6,162 / 281 / 276 | 99 (53) / 0 / 0 | 2,747 | 44.0 s |
   | GPT-4 / API log | 428,532 (+30,396 failed) | 2,708 / 273 / 95 | 46 (3) / 0 / 2 (1) | 2,793 | 33.0 s |

   The conversation-log strata fail (95 and 2 determined TRAIN windows).
4. **What the development data already show.** Determined windows thin out after day 54. In
   ChatGPT / API log, CAL-A and CAL-B hold 26 and 25 a day, against 112 a day in TRAIN, and no
   breach episode. Configuration selection is therefore vacuous (grid-order fallback), and the TRAIN SLO
   may be rarely or often exceeded in TEST; both are reported as found.

## 4. Hypotheses and analysis

HP1, HP2 (with its equivalence co-primary and first-episode version), HP2-lead and HP3 exactly as
in `PROTOCOL_P.md` section 3, pooled over the two strata of section 3 here, with
`python -m experiments.production.run burstgpt --test` once and
`python -m experiments.production.analyze results/production/burstgpt/test`. The 60 s width and
the SLO quantiles 0.8 and 0.95 are the registered sensitivity analyses. If fewer than 29 eligible
TEST episodes are pooled, the result is reported as underpowered.

## Deviation log

- **Q1 (2026-11-04 16:55 MST, after the TEST run).** The analysis changes of `PROTOCOL_P.md`
  deviation P2 (b) and (c) apply here too: Holm across the two strata for the per-stratum
  equivalence bounds, as registered, and the post-hoc robustness outputs (`robustness.json`,
  `gbt_seeds.csv`). The BurstGPT result was already reported as underpowered (24 eligible
  episodes, below the 29 that the margin needs); none of this changes that.
- **Q2 (2026-11-05, disclosure found in the remediation of the external audit, finding F10; after
  the TEST run).** The header says the TEST days were not read for latency before this
  registration. That is true of every window quantile, SLO, breach and episode, but not of the
  `Elapsed time` column itself: `experiments/production/bg_dev.py`, run at about 15:20-15:23,
  before the registration at 15:49, computed the share of successful requests with an elapsed time
  of 0 s over all 110 days, TEST days included (`zero_elapsed_share_of_successes` in
  `results/production/burstgpt/counts.json`). The descriptive statistics in section 2 (never
  missing or negative; 2,794,838 of 4,956,058 successful requests at 0 s, with median responses of
  10 and 88 tokens; a median of 58 output tokens per second) count every successful request of
  all 110 days, so they were computed over the TEST days too. The code that produced the last
  two figures was not kept; `experiments/production/bg_q2_check.py` recomputes all of them
  (`results/production/burstgpt/q2_check.json`): all 110 days give 2,794,838 of 4,956,058, medians
  of 10 and 88 tokens and 58.5 tokens per second, as section 2 says; days 0-76 alone give
  1,976,788 of 3,509,875, 7 and 85 tokens and 47.5 tokens per second. These figures describe the
  column's resolution and quality. No registered choice depends on them: the window widths,
  splits, strata and SLO rule are those of `PROTOCOL_P.md` and the development-day traffic rule.
  The header now carries a pointer to this entry; section 2 is left as registered.
- **Q3 (2026-11-05, found by the independent recomputation of the remediation, after the TEST
  run).** Section 3's table gives 2,793 determined TEST windows for GPT-4/API, counted by
  `bg_dev.py` on 300 s windows anchored at timestamp 0. The registered analysis anchors each
  day's windows at the first record, 110 s later, and on that grid the count is 2,800
  (ChatGPT/API's 2,747 is the same on both grids). The figure served only the traffic rule's
  threshold of 200 determined TEST windows, so no stratum or registered choice changes; the table
  is left as registered (`experiments/reverify/production.py`, `results/reverify/production.json`).
