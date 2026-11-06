# Protocol P4: an independent deployment, the one-year serving trace

This study is new. It was designed after the external review of the v0.2 manuscript asked for
evidence from a genuinely different deployment and across independent days, and after the trace
that the manuscript called "announced, not released" turned out to be public. Everything below was
fixed in the order stated, and **the commit that adds this file, pushed to the pull request, is the
registration** of its confirmatory analyses. Changes after registration go to the deviation log at
the end, with date, reason and what was known then.

Who did what: the study was designed, implemented and executed by an AI system (Claude) under the
direction of the first author, within the same project; nothing in it has been reviewed by a person
yet (`docs/AUTHOR_CHECKLIST.md`). The design copies the registered FreeInference study
(`docs/PROTOCOL_P.md`) wherever possible, so that the new trace answers the same question with the
same detectors and rules; what is new is said where it appears.

## 0. What was read before registration

1. **Discovery** (2026-11-06, 09:05-09:16 MST): the dataset card, file list and sizes, and the
   Parquet footers of all 45 shards (schemas, row-group counts and the minimum and maximum start
   time of each row group). No row was read.
2. **Development data** (09:16-09:25): for trace days 282-323, per model (`chute_id`),
   endpoint and day, the number of requests and the number with a finite, non-negative TTFT.
3. **TEST-period traffic** (09:25-09:31): for trace days 324-366, per model, endpoint and day,
   the number of requests, from the columns `function_name`, `chute_id` and `started_at` only. **The
   TTFT column of a TEST day was not read**, so not even its missing share is known.
4. **Development latency** (from 09:33): the six registered strata's requests of days 282-323
   with their TTFT (`python -m experiments.production.chutes extract --dev`), windows, SLOs and
   episodes (`python -m experiments.production.chutes_dev`, `results/production/chutes/dev.json`),
   the choice of the day-level bound by simulation on the development days' structure
   (`python -m experiments.production.day_level_design`, 09:46:38-09:47:59), and the end-to-end
   rehearsal with CAL-B standing in for TEST (`results/production/chutes/rehearsal/`, in-sample,
   not results; run 09:46:44-09:50:36, its first output written at 09:48:08, after the bound was
   chosen; analysed at 09:55).

The TEST days' TTFT is read once, by `python -m experiments.production.chutes extract --test`
followed by `python -m experiments.production.run chutes --test`, after this file is pushed.

## 1. Questions

- **RQ1.** On a serving platform independent of every trace analysed so far, does the p90-p75 spread
  add early warning of p95 TTFT SLO breaches to a forecaster that already sees the p95 level, at a
  fixed false-alarm rate?
- **RQ1-day.** Does any such gain hold on a new day, rather than on average over the episodes of the
  observed period? The earlier studies' registered bounds are about an episode drawn from their TEST
  period and assume independent episodes; this one also registers days as the units.
- **RQ2.** Does the delayed-feedback tracker hold its false-alarm target on these streams?

Here the windows are large (hundreds to thousands of requests), which is the regime in which the
manuscript's mixture analysis says the spread can lead the p95 at all.

## 2. Data

"A Year in LLM Serving — Chutes Production Trace" (Nixon, Durbin, Standhartinger, Gunawi and Yang
2026, arXiv:2608.13573; CC BY 4.0;
[dataset](https://huggingface.co/datasets/harvardMadsys/chutes_metadata), revision
`85722e694bf7bb8a5a5ccdf70424fa5998372467`): 6,122,413,756 API invocations of 9,174 models on a
serverless serving platform over one year, in 45 Parquet shards (94.3 GB) ordered by start time.
Per invocation: endpoint, model (`chute_id`), anonymized user, serving instance, start and
completion times, input, output and cached tokens, and `ttft` (time to first token, seconds).

What the card does not say, and what follows from it:

- **Normalized time.** Timestamps preserve relative timing but not dates, so a "day" is a 24-hour
  block counted from the first timestamp (day 0 starts at it). The trace covers 366.8 such days.
  Day of the week and time of day are unknown.
- **Where TTFT is measured** is not documented (the platform's API layer is the likely point). It is
  recorded only for the streaming endpoints `chat_stream` and `completion_stream`; on the
  development days 92% of `chat_stream` and 96% of `completion_stream` requests carry one. The
  latency studied is therefore the TTFT the platform recorded for streaming requests of one model.
- **Failed requests.** Whether failed or rejected requests are in the trace is not documented.
  Requests without a finite, non-negative TTFT have status `error` here and are not latencies.
- **Partial reads.** Only four columns of the needed row groups are fetched (HTTP range requests),
  so the publisher's file digests cannot be checked; the revision pins the content
  (`experiments/production/chutes.py`).

## 3. Hypotheses (confirmatory)

All on the TEST days of the six registered strata (section 4). Per-run tracking restarts the
tracker each day from its CAL-B threshold; chained tracking carries it across days.

- **HP4-1 (calibration, RQ2).** Chained tracking keeps every detector's false-alarm rate on normal
  TEST windows within 3 percentage points of alpha in each stratum, at alpha in
  {0.01, 0.025, 0.05, 0.1, 0.2}, with a day-cluster bootstrap interval, beside the native,
  split-conformal and PAC thresholds.
- **HP4-2 (primary, RQ1; the earlier studies' analysis).** Pooled over strata, per-run tracking at
  alpha = 0.05: SIT-forecast detects early more eligible TEST episodes than SIT-level (exact
  two-sided McNemar test at level 0.05). **Co-primary:** the one-sided 95% Clopper-Pearson upper
  bound on P(only SIT-forecast detects) is below 10 points. *Estimand:* an eligible episode drawn
  from the observed TEST period; the bound assumes independent episodes.
- **HP4-3 (co-primary, RQ1-day).** Days are the units; within a day, episodes may depend on each
  other in any way, and days are assumed independent. For a TEST day with at least one eligible
  episode (all strata pooled), p_d is the share of its eligible episodes that only SIT-forecast
  detects early, and q_d the share that only SIT-level detects. The estimand is
  theta = E[p_d], the share for a new day with each day weighted equally; it bounds the day-averaged
  recall gain E[p_d - q_d]. (a) "No practically meaningful gain on a new day" is concluded if the
  one-sided 95% upper confidence bound on theta is below 10 points. The bound is the betting
  bound of Waudby-Smith and Ramdas (2024) with a fixed bet, lam = 0.95 / (1 - m) against each
  candidate mean m, days in time order; it is valid for independent [0, 1]-valued day shares with
  no other assumption. The bet was chosen before registration by
  `experiments/production/day_level_design.py` (section 4, item 7). (b) An exact two-sided sign test
  over days with p_d != q_d (`experiments/production/day_level.py`).
- **Secondary.** The HP4-2 analyses on each day's first eligible episode and per stratum (Holm
  across strata); a day-cluster bootstrap interval for the recall difference; paired lead times
  (Wilcoxon); SIT-forecast against the other eight detectors (McNemar, Holm); AUROC of pre-breach
  against normal windows; for HP4-3, two more conservative valid bounds: Clopper-Pearson on the
  days with at least one episode that only SIT-forecast detects, and the betting bound with the
  predictable plug-in bets.
- **Registered sensitivity analyses,** run after the primary one with the same code: 60 s windows,
  and the SLO rules with the 0.8 and 0.95 quantiles.

**Power, stated before the data.** With 43 TEST days the best any valid day-level bound can do
is 6.7 points (all shares zero). In the design simulation (section 4, item 7) the registered bound
concluded "below 10 points" with probability 1.00, 0.99 and 0.88 when theta is 0, 0.01 and 0.02,
0.03 when theta is 0.05, and 0 when theta is 0.10 (its coverage). It therefore cannot separate a
gain of 3-10 points from none: a bound above 10 points is inconclusive, not evidence of a gain.
HP4-2 needs at least 29 eligible episodes to reach the margin at all (`docs/PROTOCOL_B.md` section
6, correction C1); the development days held about 30 eligible episodes per day.

## 4. Design choices made on development data

Each choice below was made after the reads of section 0, items 1-4, and before any TEST-day TTFT
was read.

1. **Splits by trace day:** TRAIN days 282-309 (28 days), CAL-A 310-316, CAL-B 317-323, TEST
   324-366 (43 days; the trace ends 0.82 days into day 366). The design ends with the trace so that
   TEST is the longest stretch of new days available; the study uses the last 85 days of the year.
2. **Runs are trace days.** A request is placed in the day and the window in which its TTFT became
   observable (start + TTFT; a request without a TTFT at its start). Days without a determined
   window are dropped.
3. **Window width: 300 s** (primary), as in the FreeInference study, with H = 4 (a 20-minute
   warning horizon) and n_min = 20; 60 s is a registered sensitivity analysis. Requests per 300 s
   window on the development days (median): DeepSeek-V3-0324-TEE 2971, DeepSeek-V3.2-TEE 1634, Qwen3-235B-A22B-Instruct-2507-TEE 551, gpt-oss-120b-TEE 290, GLM-4.7-TEE 369, GLM-4.6-TEE 419.
4. **Strata.** A (model, streaming endpoint) pair is analysed if it has at least 5,760 requests with
   a TTFT (20 per 300 s window on average) on every development day and at least 5,760 requests
   (counted from start times, latency not read) on at least 39 of the 43 TEST days; the six with
   the most development requests with a TTFT are registered. In development-volume order, the
   pairs that fail are DeepSeek-TNG-R1T2-Chimera (9 TEST days above the floor),
   Mistral-Nemo-Instruct-2407 (`completion_stream`, 18), Mistral-Small-3.1-24B (18) and
   Mistral-Small-3.2-24B (20); DeepSeek-R1T-Chimera, gemma-3-27b-it and gemma-3-4b-it fail on the
   development days. The six registered strata, all `chat_stream`:

   | Stratum | Development requests (without TTFT) | Requests per 300 s window, median (10th percentile) | Determined windows TRAIN / CAL-A / CAL-B | Episodes (eligible) TRAIN / CAL-A / CAL-B | SLO (q0.8, q0.95) |
   |---|---|---|---|---|---|
   | deepseek-ai/DeepSeek-V3-0324-TEE | 38,052,175 (3.1%) | 2,971 (2393) | 8,064 / 2,016 / 2,016 | 133 (131) / 45 (45) / 54 (52) | 10.73 s (8.29, 13.91) |
   | deepseek-ai/DeepSeek-V3.2-TEE | 25,256,195 (18.4%) | 1,634 (461) | 8,058 / 2,013 / 2,016 | 108 (108) / 1 (1) / 13 (13) | 37.43 s (27.04, 43.74) |
   | Qwen/Qwen3-235B-A22B-Instruct-2507-TEE | 8,243,628 (6.1%) | 551 (212) | 8,055 / 2,003 / 1,887 | 233 (224) / 71 (69) / 70 (63) | 3.67 s (3.01, 4.71) |
   | openai/gpt-oss-120b-TEE | 7,713,135 (4.9%) | 290 (64) | 7,862 / 2,014 / 1,977 | 199 (177) / 7 (7) / 42 (39) | 2.51 s (1.85, 3.42) |
   | zai-org/GLM-4.7-TEE | 5,652,747 (15.0%) | 369 (231) | 8,043 / 2,016 / 2,016 | 69 (67) / 3 (3) / 9 (8) | 62.46 s (29.37, 99.27) |
   | zai-org/GLM-4.6-TEE | 4,631,733 (4.9%) | 419 (72) | 8,019 / 2,016 / 1,807 | 176 (169) / 26 (25) / 61 (59) | 15.64 s (10.05, 28.92) |

   TEST days with at least 5,760 requests (counts only): 43 of 43 for the first five, 40 for GLM-4.6-TEE.

5. **SLO.** The original rule per stratum: the 90th percentile of determined TRAIN-window p95, on
   development data 10.73 s (DeepSeek-V3-0324-TEE), 37.43 s (DeepSeek-V3.2-TEE), 3.67 s (Qwen3-235B-A22B-Instruct-2507-TEE), 2.51 s (gpt-oss-120b-TEE), 62.46 s (GLM-4.7-TEE), 15.64 s (GLM-4.6-TEE). Sensitivity: the 0.8 and 0.95 quantiles.
6. **What the development data already suggest, stated so it cannot be retrofitted.**
   Eligible episodes are plentiful in TRAIN (67-224 per stratum) and in the pooled
   development days (about 30 per day), so HP4-2 will have hundreds of TEST episodes if the TEST
   days resemble development. Configuration selection on CAL-A is close to vacuous in three
   strata (1, 3 and 7 eligible CAL-A episodes for DeepSeek-V3.2-TEE, GLM-4.7-TEE and
   gpt-oss-120b-TEE); the registered fallback (longer median lead, then fewer false alarms, then
   grid order) applies to every detector alike. DeepSeek-V3.2-TEE and GLM-4.7-TEE have SLOs of
   37 and 62 s: their p95 is set by a slow subpopulation of requests (a heavy upper tail), and 18%
   and 15% of their development requests carry no TTFT. The windows are large (hundreds to
   thousands of requests), so if the spread anticipates breaches anywhere in this study, the
   mixture analysis of the manuscript says it is here.
7. **The day-level bound** (HP4-3a) was chosen by `experiments/production/day_level_design.py`
   from six valid candidates, by the rule written in that file before it ran: the highest mean
   probability of a bound below 10 points when theta is 0, 0.01 or 0.02, on 43 simulated days
   whose episode counts are drawn from the 42 development days and whose day rates vary with
   intra-day correlation 0.1. Results (`results/production/chutes/day_level_design.csv`), as the
   probability of concluding at theta = 0 / 0.01 / 0.02 / 0.05: fixed bet c = 0.95: 1.00 / 0.99 /
   0.88 / 0.03; c = 0.9: 1.00 / 0.99 / 0.80 / 0.01; c = 0.75: 1.00 / 0.69 / 0.19 / 0; c = 0.5 and
   the plug-in bets: 0 throughout; Clopper-Pearson on days with any such episode: 1.00 / 0.01 / 0
   / 0. None concluded at theta = 0.10. Chosen: c = 0.95.

## 5. Analysis

`python -m experiments.production.chutes extract --test`, then
`python -m experiments.production.run chutes --test` (once), then
`python -m experiments.production.analyze results/production/chutes/test` and
`python -m experiments.production.day_level results/production/chutes/test`; the code of all four
is committed with this file. Detectors, grids, selection, calibration rules (eta = 0.02B, PAC delta 0.1), labels and
metrics are the earlier studies' (`experiments/registry.py`, `experiments/evaluate.py`), unchanged.
Statistical treatment as in `docs/PROTOCOL_P.md` section 5, plus HP4-3.

Exploratory, labelled as such if run: the guarantee analyses of `experiments/production/guarantee.py`
and the spread pairings of `spread_vs_static.py` and `spread_raw.py`.

## Deviation log

- **D1 (2026-11-06, 10:12:46 MST), an unplanned interim read of TEST outcomes.** The TEST
  extraction ran 10:03:30-10:07:50 and the registered TEST run started at 10:07:57. At 10:12:46,
  while that run was still going (three of six strata written), a post-hoc script written for the
  other sources (`experiments/matched_fa.py`, matched false-alarm rates) also read the three
  finished strata's TEST episodes and printed their discordant counts under per-run tracking
  (13 episodes detected early only by SIT-forecast and 18 only by SIT-level, of 595 eligible).
  Every registered choice had been fixed at registration and none was changed; the registered run
  continued unchanged, and the registered analyses were run once, on its complete output, by the
  commands of section 5. The script now reads a source only after its run has finished.
- **D2 (2026-11-06, after the TEST analysis), a correction of wording, not of the analysis.**
  Section 3 says the HP4-3 bound "is valid for independent [0, 1]-valued day shares with no other
  assumption". The running betting bound also needs the days to share the mean theta (identically
  distributed days), which the estimand, the share for a new day, presumes; the module docstring
  registered with this file says so, though two of its lines said only "independent" (corrected,
  computation unchanged). Checked post hoc (`experiments/production/day_level_checks.py`): with
  days of different means the running bound can fail completely (70% quiet days, then high days
  averaging 10 points: wrongly below 10 in every replication), while its final-time form, which
  covers the average of the observed days' means, does not; on the TEST days both give 9.6. The
  TEST days show trends (episodes per day fall; the share of requests without a TTFT varies from
  0 to 91% of a stream's day), so the statement about a new day rests on an assumption these data
  question; the statement about the 43 observed days does not.
- **D3 (2026-11-06, found by the final AI review pass), disclosures about the development reads.**
  (a) The development extraction fetched whole Parquet row groups, so the TTFT values of the row
  group straddling days 323 and 324 were read into memory and then discarded by the day filter
  (with 25 requests of the busiest stream that started on day 323 and were observed on day 324);
  none was stored, summarized or used, but section 0's "the TTFT column of a TEST day was not read"
  is not literally true. (b) The share of requests without a TTFT rose in CAL-B in two streams
  (DeepSeek-V3-0324 from 1% in TRAIN and CAL-A to 14%; gpt-oss-120b from 1-6% to 7%), which the
  development data showed before registration; section 4 reported only the development-wide shares.
  On TEST the shares were 47% and 57% for the two DeepSeek streams and 21% for gpt-oss-120b and
  Qwen3-235B (3-18% on development days). Requests without a TTFT are excluded from the windows
  by the registered rule. (c) The development extraction had no lookback before day 282, so the
  slowest requests started on day 281 are missing from day 282 (a small downward bias in TRAIN's
  first hour). (d) The guard in `chutes.py` checked that this file was committed, not that it was
  pushed or that the code was unmodified; the local reflog shows the push at 10:03:22, 8 s before
  the TEST read, and the registered code was unchanged when it ran.
