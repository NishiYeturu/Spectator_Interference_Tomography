# Data access before and after registration (v0.2; audit finding F10)

The v0.2 manuscript said that every study "was registered before its held-out data were read". Two
documented exceptions make that sentence false as written, although neither touched an outcome
statistic. This file reconstructs, for each v0.2 study, what was read when, from commit times,
the run logs and the deviation logs, and gives the wording that the record supports. Times are
local (MST); the full timeline is `docs/CHANGES_V2.md` section 2.

Kinds of access, from least to most informative about the held-out outcomes:

1. **Discovery and download**: files fetched and hashed; nothing parsed.
2. **Schema inspection**: column names and types, on development data or a sample.
3. **Counts**: request counts and window occupancy from submission or start times.
4. **Data-quality statistics of a held-out latency column**: missing, negative or zero values,
   resolution, ratios that describe the column, without windows.
5. **Development analysis**: windows, SLOs, breaches and episodes of development (TRAIN, CAL-A,
   CAL-B) data only.
6. **Held-out outcome analysis**: the registered evaluation of TEST data.
7. **Post-hoc analysis** of data already read in step 6.

| Study | Registered | Before registration (held-out data) | First held-out outcome read | Post hoc |
|---|---|---|---|---|
| FreeInference (`PROTOCOL_P.md`) | 15:07:25, pushed 15:07:27 | (1) all weeks; (3) occupancy of all weeks; **(4) `ttft_ms` of the TEST weeks read to count invalid values and to place requests at start + TTFT for occupancy counts, with no latency statistic output** (`fi_counts.py`, 14:51; deviation P1) | 15:07:32 | P2 (c), robustness and dependence analyses, the spread pairing |
| BurstGPT (`PROTOCOL_P2.md`) | 15:49:28, pushed 15:49:31 | (1) the file; (3) TEST-day traffic from submission times; **(4) share of 0 s elapsed times, zero counts, response lengths and tokens per second over all 110 days, TEST days included** (`bg_dev.py` and the protocol's section 2, about 15:20-15:23; deviation Q2, found on 2026-11-05) | 15:49:45 | Q1, robustness and dependence analyses |
| Coding agent (`PROTOCOL_P3.md`) | 17:35:29, pushed 17:35:30 | (1) all seven archives downloaded; TEST archives not opened; their SHA-256 pushed at 19:14:52, 83 s before they were first opened | 19:16:15 (`TEST_READ.txt`) | R2 correction, timestamp sensitivity (F11), dependence analyses |
| Campaign B (`PROTOCOL_B.md`) | 14:46:33, pushed 14:46:34 | none: the runs did not exist yet. During the campaign, (3)-type operational checks of TEST runs: an exclusion check at about 23:15 counted server exits and non-timeout error statuses of b-10 to b-19 (the protocol's exclusion rule), reading no latency | 00:52:44 (one registered analysis after the last run) | C3 correction, sketch validation (F08), dependence analyses |
| One-year serving trace (`PROTOCOL_P4.md`) | 2026-11-06 10:03:19 (`e4c28b0`), pushed at 10:03:22 by the local reflog of the remote-tracking branch (the host's event feed did not yet list the push when checked) | (1) dataset card and the Parquet footers of all 45 shards; (3) request counts per model, endpoint and day of the TEST days from `function_name`, `chute_id` and `started_at` only; **the TEST days' TTFT column was not read** | 10:03:30, 11 s after the registration commit (`results/production/chutes/TEST_READ.txt`); an unplanned interim read of three finished strata by a post-hoc script during the registered run (deviation D1) | matched false-alarm rates, crossing order, day-level checks, power |
| GenTD26 | not registered (exploratory, labelled as such) | -- | -- | all of it |

What this supports, and what the manuscript now says: each study's protocol was committed and
pushed before its primary held-out outcome analysis; before registration, two data-quality steps
read held-out latency columns (FreeInference's TTFT for invalid-value and occupancy counts, P1;
BurstGPT's elapsed times for resolution and descriptive statistics, Q2) without computing any
window quantile, SLO, breach or episode. Whether those reads could have influenced a registered
choice is a judgment: the registered choices (window widths, splits, strata, SLO rule, decision
rules) are listed in each protocol with the development data that fixed them, and none uses the
statistics read. The record cannot show the absence of an unrecorded look; it shows what the
scripts and logs did.
