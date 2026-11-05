# Protocol P3: SIT on the GitHub Copilot coding-agent trace (registered before the TEST read)

**Status: registered.** This file is committed and pushed before any of the three TEST archives
(2026-06-05, 06-06, 06-07) is opened. The development analysis it relies on read only the four
development archives, without the calls they hold that were observed in the TEST period
(`experiments/production/ghcp.py`, `results/production/ghcp/dev.json`). It is an extension of the
v0.2 production study, not part of any earlier registration.

## 1. Data

- **Source.** GitHub release `ghcp-coding-agent-2026` of the Azure Public Dataset repository:
  a uniformly sampled slice of GitHub Copilot agentic sessions, 2026-06-01 to 06-07 (UTC), with
  per-call timing, anonymized model labels, results and token counts and no content (Liu, Qiu,
  Goiri, Fonseca, Bianchini and Choukse, "Agentic Coding in the Wild", arXiv:2608.00101). License
  CC BY (repository license). Seven archives, one per session date, 3.2 GB in total; raw files
  are git-ignored and their SHA-256 digests are recorded in `data/production/ghcp/files.sha256`
  before the TEST archives are opened. The publisher gives no checksums.
- **Latency.** End-to-end duration of each successful LLM call (`result` Success and
  `status_code` OK), observed when the call ends. The development probe showed that a call's
  `timestamp` marks its end (99.95% of 154,841 consecutive call pairs are consistent with that,
  71% with a start time). Calls that failed, were cancelled or had a non-OK status are errors with
  no latency (1.4% of development calls). This is not TTFT. Durations grow with output length:
  Spearman 0.69-0.89 against completion tokens on TRAIN, by model.
- **Placement.** Each call is placed by its own end time, whatever its archive. Runs are UTC days.

## 2. Splits

| Split | UTC days | Weekday |
|---|---|---|
| TRAIN | 2026-06-01, 06-02 | Monday, Tuesday |
| CAL-A | 2026-06-03 | Wednesday |
| CAL-B | 2026-06-04 | Thursday |
| TEST | 2026-06-05, 06-06, 06-07 | Friday, Saturday, Sunday |

The archive sizes, the only TEST-period information used, put Saturday and Sunday at about a
fifth of a weekday's sessions (124 and 139 MB against 573-621 MB for Monday-Thursday; Friday 548
MB). TEST therefore contains a large traffic shift by design. Nothing is re-chosen after TEST is
read.

## 3. Strata, windows and SLO (choices made on development data)

- **Primary: 15 s windows**, the original SIT definition (no width deviation), H = 4 (one-minute
  horizon), n_min = 20. Strata: every model with at least 80% of its CAL-B windows determined at
  15 s on development data: **Model A** (5,582 of 5,760) and **Model B** (5,042 of 5,760). The
  next model, C, has 68%. At weekend traffic many 15 s windows will be undetermined; that is part
  of the test.
- **Secondary (registered): 60 s windows**, strata with at least 80% of CAL-B windows determined
  at 60 s: Models A, B, C, D, E, F, G, H and I (83-100%). Models J, K, L and the tool model fall
  below (23-57%) and are not analysed.
- **SLO**: the testbed rule per stratum, the 90th percentile of determined TRAIN-window p95.
  Development values: 41.2 s (A) and 33.8 s (B) at 15 s; 25.5-56.5 s across the nine strata at
  60 s. Sensitivity at 15 s: the 80th and 95th percentiles.
- **Development counts at 15 s** (determined windows TRAIN / CAL-A / CAL-B; eligible episodes):
  Model A 11,333 / 5,642 / 5,582 windows, 668 / 318 / 254 episodes; Model B 10,055 / 5,145 / 5,042
  windows, 525 / 262 / 247 episodes. With the SLO at the TRAIN 90th percentile, breaches are
  frequent and short at this width.

Detectors, grids, calibration rules (eta = 0.02B, PAC delta 0.1), labels and metrics are the
testbed's, unchanged, as in `PROTOCOL_P.md`.

## 4. Hypotheses (confirmatory, on TEST)

- **HP1 (calibration).** Chained tracking keeps every detector's false-alarm rate on normal TEST
  windows within 3 points of alpha in each primary stratum, at alpha in {0.01, 0.025, 0.05, 0.1,
  0.2}.
- **HP2 (primary).** Pooled over the primary strata, under per-run tracking at alpha = 0.05,
  SIT-forecast detects early more eligible TEST episodes than SIT-level: exact two-sided McNemar
  at 0.05.
  - **HP2-equivalence (co-primary), with dependence built in.** The spread adds no practically
    meaningful early warning only if **both** the one-sided 95% Clopper-Pearson upper bound on
    P(only SIT-forecast detects) **and** the same bound after the Kish design effect for
    clustering of episodes by UTC hour of TEST are below 10 points. (The independent review of
    the FreeInference result showed that one day can hold several discordant episodes; this
    condition is registered here before the data are seen.)
  - Also reported: the cluster bootstrap by hour and by day, the first episode per day, per
    stratum with Holm, and the bound with one more forecast-only episode.
  - **HP2 under chained tracking**, reported beside the primary (the FreeInference sign depended
    on the rule).
- **HP2-lead** (Wilcoxon on episodes both detect) and **HP3** (SIT-forecast against each other
  detector, Holm; AUROC of pre-breach against normal windows), as in `PROTOCOL_P.md`. The GBT
  forecaster is deterministic here (no subsampling), so its ten seeds coincide; seed 0 is
  reported.

If fewer than 29 eligible TEST episodes are pooled at 15 s, HP2 is reported as underpowered.
The 60 s analysis tests the same hypotheses pooled over its nine strata and is secondary.

## 5. Procedure

1. Record the archives' SHA-256 digests.
2. Rehearse the whole pipeline on development data, CAL-B standing in for TEST
   (`python -m experiments.production.run ghcp --rehearsal`); its numbers are not results.
3. Convert all seven archives with every call (`python -m experiments.production.ghcp all`).
   This is the first read of the TEST archives.
4. `python -m experiments.production.run ghcp --test` (15 s), then `--width 60` and the SLO
   sensitivity runs; `python -m experiments.production.analyze` on each output directory. The
   co-primary decision is `equivalence_shown_cp_and_hour_clusters` in `equivalence.json`; the
   hour-cluster design effect is in `robustness.json`.

All code named here is committed with this file; `run.py`, `analyze.py` and `ghcp.py` change
after this commit only to fix a defect, which the deviation log will record.

## 6. Reported regardless of outcome

Every stratum's counts (calls, errors, windows, determined windows, episodes, eligible episodes)
by split and by TEST day; every detector's false-alarm rate and early recall per stratum and
pooled; HP1 and HP2 whatever the result; any stratum or day dropped and why.

## Deviation log

- **R1 (2026-11-04 17:45 MST, before the TEST read; commit `17e1085`).** `run.py` now drops the
  calls of unregistered models before building request records, because the full table of 9.3
  million calls with string ids would strain the host's memory. Each stratum is evaluated on its
  own model's calls in either version, so no result can change.
- **R2 (2026-11-04 about 20:00 MST, after the TEST read; a correction of section 4, not a change
  of analysis).** Section 4 says the GBT forecaster is deterministic here, so that its ten seeds
  coincide. On this trace they do not (`results/production/ghcp/test/gbt_seeds.csv`): GBT's early
  recall ranges from 15.0% to 22.8% over seeds. The gradient-boosting library enables early
  stopping on a random 10% validation split when a training set exceeds 10,000 rows, and the 15 s
  TRAIN splits do (11,333 and 10,055 determined windows for Models A and B); the 300 s splits of
  the other traces do not, which is why their seeds coincide. The statement was carried over from
  those traces without a check. Seed 0 stays the reported configuration, as registered, and the
  range over the ten seeds is reported beside it, as the testbed protocol does. No other analysis
  uses GBT.
