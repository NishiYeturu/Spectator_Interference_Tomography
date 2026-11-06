# Protocol for the production-trace study (v0.2 extension)

This study is **not** part of the v0.1 pre-registration (`docs/PROTOCOL.md`) or of Campaign B
(`docs/PROTOCOL_B.md`). It was designed after those, on public production traces. Everything in it
was fixed in the order below, and the commit that adds the filled-in version of this file is the
registration of its confirmatory analyses.

1. Schema, documentation and request counts of every week were inspected (counts are traffic, not
   outcomes).
2. Latency was inspected **only in the development weeks** (TRAIN and CAL). Every script that
   reads latency takes an explicit list of weeks; the TEST weeks are read once, by
   `python -m experiments.production.run freeinference --test`, after this file is committed.
3. Choices informed by development data (strata, window width, SLO feasibility) are listed in
   section 4 with the development numbers that informed them.

## 1. Questions

- **RQ1.** On measured production TTFT, does the p90-p75 spread add early warning of p95 SLO
  breaches to a forecaster that already sees the p95 level, at a fixed false-alarm rate?
- **RQ2.** Does the delayed-feedback tracker hold its false-alarm target on production streams with
  distribution shift, sparse traffic and restarts, and how far is the realized error from the
  bound of Theorem 1?

Production traces are observational: no result here says why latency changed.

## 2. Data

**FreeInference Agentic Trace** (Nixon, Tian, Zheng, Gunawi and Yang 2026; CC BY 4.0;
[dataset](https://huggingface.co/datasets/harvardMadsys/freeinference_agentic_trace), revision
`bb26cf72c9c20f2b05f765d88548156a74d3c253`; [code](https://github.com/HarvardMadSys/freeinference_agentic_trace)).
Sixteen weekly releases (2026-05-17 to 2026-09-05) of coding and assistant agents calling LLMs
through the FreeInference gateway: 12,002 sessions, 1,186,582 requests, per the card. Timing is
recorded **at the gateway**: request receipt (`start_ms`), first token from the upstream provider
(`ttft_ms` after receipt) and completion (`end_ms`). The latency studied is therefore
production-measured TTFT of third-party model providers as seen by a gateway, including network
and provider queueing. It is the quantity a gateway operator would monitor.

**As released and verified** (`experiments/production/fi_counts.py`, `results/production/freeinference/counts.json`;
every file checked against the publisher's SHA-256, `data/production/freeinference/files.sha256`):

- The processed tables hold **1,222,199 requests in 14,036 sessions**: 12,002 top-level sessions
  with 1,186,582 requests (the card's numbers exactly) plus 2,034 subagent sessions with 35,617
  requests. All are gateway requests; all are used.
- 267 accounts, 14 agent harnesses, 17 models, 11 anonymized providers (A-K). 99.9998% of requests
  stream. 347 requests have no recorded TTFT (status `error` here); there are no negative TTFTs,
  no missing start times and no duplicate (session, step) keys.
- **Only completed requests are released**: finish reasons are `tool_calls`, `stop` or `length`.
  Failed or timed-out requests are not in the trace, so the TTFT distribution cannot be corrected
  for censoring, and an outage that fails requests is invisible to any latency monitor here.
- **The release is a filtered subset of the gateway's traffic**: sessions whose first request
  names no known harness were excluded, 1,729 sessions over the 16 weeks (per-week manifests).
  Window counts and quantiles describe released traffic only.
- Traffic grows about eighteen-fold, from 6,859 requests in the quietest week to 190,544 in the
  busiest, and the model mix changes: the busiest stratum (`deepseek-v4-flash` on provider A)
  first appears in week 8.

**Measurement point and clock.** Timestamps are the gateway's (milliseconds since the epoch, UTC).
A request's TTFT becomes observable at `start_ms + ttft_ms`, which is the time used to place it
in a window. Requests observed outside the UTC days of their own release week are dropped. Some
weekly releases also contain a day file for the day before the week begins (for example, the week
of 2026-08-30 contains `traces/2026-08-29.jsonl`), so this rule matters at week boundaries. The
number dropped is recorded per stratum.

## 3. Hypotheses (confirmatory)

All on the TEST weeks of the four registered strata (section 4); per-run tracking means the
tracker restarts each UTC day from its CAL-B threshold, chained tracking carries it across days.

- **HP1 (calibration, RQ2).** Chained tracking keeps every detector's false-alarm rate on normal
  TEST windows within 3 percentage points of alpha in each stratum, at alpha in
  {0.01, 0.025, 0.05, 0.1, 0.2}. Reported per stratum with a day-cluster bootstrap interval,
  beside the native, split-conformal and PAC thresholds, which do not adapt.
- **HP2 (primary, RQ1).** Pooled over strata, under per-run tracking at alpha = 0.05,
  SIT-forecast detects early more eligible TEST episodes than SIT-level: exact two-sided McNemar
  test at level 0.05.
  - **HP2-equivalence (co-primary).** The spread adds no practically meaningful early warning if
    the one-sided 95% Clopper-Pearson upper bound on P(only SIT-forecast detects) is below
    10 points.
  - The same on each day's first eligible episode only, and per stratum (Holm across strata), and a
    95% interval for the recall difference from 2000 bootstrap resamples of whole days.
- **HP2-lead (secondary).** Paired lead-time difference on episodes both detect (Wilcoxon).
- **HP3 (secondary).** SIT-forecast against each other detector (exact McNemar, Holm), and the
  AUROC of pre-breach against normal windows for SIT-forecast, SIT-level, SIT-spread and static
  p95.

If fewer than 29 eligible TEST episodes are pooled, the 10-point margin cannot be reached
(`docs/PROTOCOL_B.md` section 6 and its correction C1); the result is then reported as underpowered, whatever its
direction.

## 4. Design choices made on development data

Each choice below was made after looking at the development weeks (latency) and at TEST-week
request counts (traffic only), and before any TEST-week latency was read.

1. **Window width: 300 s (primary), 900 s (sensitivity).** The original 15 s windows are not
   feasible: over all 16 weeks only 78 and 114 windows of the two busiest strata hold the
   n_min = 20 requests a quantile needs, and every other stratum has none. This is reported as the
   original definition's result on this trace. Five minutes keeps the busiest stratum's TEST
   windows dense: 6,284 of its 8,064 TEST windows are determined, judged from request start times
   alone. With H = 4 the warning horizon is 20 minutes. n_min = 20 and H = 4 are unchanged.
2. **Runs are UTC days**, the unit of per-run tracking, of the cluster bootstrap and of the
   first-episode analysis. Days without a determined window are dropped.
3. **Splits by release week:** TRAIN weeks 1-10 (2026-05-17 to 07-25), CAL-A week 11, CAL-B week 12,
   TEST weeks 13-16 (2026-08-09 to 09-05). Sessions never cross a release week, so no session is in
   two splits. Accounts do recur across splits; the task is monitoring one service over time.
4. **Strata.** A (model, provider) stratum is analysed if, at 300 s, it has at least 200
   determined TRAIN windows, 50 CAL-A and 50 CAL-B windows, and at least 200 determined TEST
   windows by request counts. Four strata qualify; each has its own SLO, models and thresholds:

   | Stratum | Dev requests | Determined windows TRAIN / CAL-A / CAL-B | Dev episodes (eligible) TRAIN / CAL-A / CAL-B | TEST determined (counts) |
   |---|---|---|---|---|
   | deepseek-v4-flash / A | 105,194 | 767 / 467 / 762 | 39 (5) / 8 (3) / 33 (15) | 6,284 |
   | glm-5.1 / B | 122,296 | 1,452 / 344 / 265 | 99 (4) / 15 (1) / 14 (2) | 226 |
   | glm-5.2 / B | 87,399 | 902 / 218 / 275 | 65 (4) / 8 (0) / 8 (2) | 1,047 |
   | minimax-m3 / C | 52,475 | 720 / 108 / 61 | 58 (6) / 7 (0) / 6 (0) | 419 |

   Every other stratum fails at least one count: for example qwen3.6-35b / A (11 CAL-B windows)
   and kimi-k2.7-code / E (5). Strata that appear only in the TEST weeks, such as glm-5.3-flash
   on providers B and D, cannot be calibrated and are not analysed.
5. **SLO.** The original rule per stratum: the 90th percentile of determined TRAIN-window p95.
   On development data this gives 47.9 s (deepseek-v4-flash/A), 23.9 s (glm-5.1/B), 30.4 s
   (glm-5.2/B) and 12.5 s (minimax-m3/C). Agentic prompts are long (development medians of
   95,000-142,000 prompt tokens per stratum) but mostly served from the provider's prefix cache
   (91-97% of prompt tokens; median uncached part 384-550 tokens). TTFT is only weakly related to
   the uncached prompt length in TRAIN (Spearman 0.01-0.29 in these strata), so the SLO is not a
   proxy for request size. Sensitivity: the 80th and 95th percentiles.
6. **What the development data already suggest, stated so it cannot be retrofitted.** Eligible
   episodes are rare where traffic is sparse: an episode is eligible only if the four windows
   before it are determined and clean. Configuration selection on CAL-A will therefore be close
   to vacuous in three strata (0-3 eligible CAL-A episodes), as in Campaign A; the registered
   fallback (ties broken by longer median lead, then fewer false alarms, then grid order) applies
   to every detector alike. The pipeline was rehearsed end to end with CAL-B standing in for TEST
   (`results/production/freeinference/rehearsal/`, in-sample, not results).

## 5. Analysis

`experiments/production/run.py --test` (once), then `experiments/production/analyze.py`; both are
committed with this file. Detectors, grids, calibration rules (eta = 0.02B, PAC delta 0.1), labels
and metrics are the testbed's, unchanged (`experiments/registry.py`, `experiments/evaluate.py`),
except that lead times are converted with the stream's own window width. Statistical treatment:
exact McNemar for paired early detection; Wilcoxon for paired leads; Holm within each family;
day-cluster bootstrap (2000 resamples) for recall differences and false-alarm rates; first episode
per day as the dependence check; Clopper-Pearson for the equivalence bound.

**Exploratory, labelled as such** (`experiments/production/guarantee.py`, written after this
registration, so its analyses are not confirmatory): how the chained
tracker's realised error compares with the Theorem 1 bound as normal windows accumulate; the
effect of a wrong starting threshold, of daily restarts, and of feedback delays longer than H.
The 900 s run and the SLO quantiles 0.8 and 0.95 are registered sensitivity analyses, run after
the primary one with the same code (`--width 900`).

## 6. Reported regardless of outcome

Every stratum's counts (requests, windows, determined windows, episodes, eligible episodes); every
detector's false-alarm rate and early recall per stratum and pooled; HP1 and HP2 whatever their
result; any stratum dropped and why.

## Deviation log

- **P1 (2026-11-04 16:40 MST, disclosure found in the v0.2 provenance review; after the TEST
  run).** Section 4 says the choices were made "before any TEST-week latency was read". That is
  true of every latency value and statistic, but not of the TTFT column itself:
  `experiments/production/fi_counts.py`, run at 14:51 before this registration, read `ttft_ms`
  for all sixteen weeks. It used it to count missing and negative values (data-quality counts)
  and to place each request at its observation time (start plus TTFT) for the window-occupancy
  counts in `counts.json`. It printed and saved no latency value, quantile, breach, episode or
  any other latency statistic for any week. The occupancy count quoted in section 4 (6,284
  determined TEST windows) came from start times. The script's docstring, which said it reads no
  latency value except to count missing ones, is corrected. No registered choice changes.
- **P2 (2026-11-04 16:55 MST, code changes after the TEST read; from the independent review).**
  (a) After the TEST run of 15:07, `GBTForecast` gained a batch `score_series` (commit
  `29902ec`) because per-window prediction was too slow; a test checks that it equals streaming
  prediction, and the TEST run repeated at 15:39 wrote the same per-stratum outputs. The analysis
  files of 15:19 were not regenerated then; they are now, from the committed outputs, and any
  change is listed in `docs/CHANGES_V2.md`. (b) `analyze.py` applied the registered Holm
  correction across strata to the per-stratum McNemar tests but not to the per-stratum
  equivalence bounds; it now does (`equivalence_p_holm_strata`). The pooled co-primary result is
  unaffected. (c) Added after the results were seen, so **post hoc**: cluster-robust versions of
  the pooled equivalence bound (design effect and cluster bootstrap, clustering by stratum-day and
  by calendar day), the bound with one more forecast-only episode, HP2 under chained tracking,
  and the SIT-forecast/GBT comparison for all ten GBT seeds (`robustness.json`,
  `gbt_seeds.csv`). They qualify HP2; they do not replace it.
