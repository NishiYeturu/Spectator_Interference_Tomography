# Independent code review of the analysis (before any result)

Date: 2026-11-04, about 02:10-02:25 MST, during the third campaign attempt and before any
detector had been run on campaign data. Reviewer: a separate AI agent that had not written the
code, briefed only with the files, the protocol and the guarantee, and told to look for leakage,
off-by-one errors, violations of the theorem's assumptions, statistical errors, departures from
the protocol, and robustness problems. It read the code and did not edit or run anything heavy.

**No problems found** in: leakage of TEST data into fitting, selection, calibration, the SLO or
native thresholds; window classes, episode eligibility, early detection, lead time and the
detector's delayed feedback (which uses exactly the NORMAL predicate, `H` windows late); the
tracker versus the assumptions of the bound; exact McNemar, Holm, the run-level bootstrap,
pooling and Wilson intervals; grids, selection and calibration settings versus the protocol.

**Risks and nits raised, and what was done** (all in `docs/DEVIATIONS.md`, D6):

| # | Finding | Severity | Disposition |
|---|---|---|---|
| 1 | SLO can land at the 120 s cap, making breaches impossible | risk | guard added; setting marked not evaluable |
| 2 | SLO rule uses determined windows; protocol says "all windows" | risk | clarified (only determined windows can breach) |
| 3 | Protocol exclusion rule not enforced; server crashes not recorded | risk | enforced in `load_campaign`; `run_one.py` records server exit |
| 4 | Transfer recomputed the spread score's native threshold under the new SLO | risk | trained native thresholds carried over |
| 5 | Wilcoxon p-values depend on the SciPy version (ties) | nit | explicit normal approximation |
| 6 | Holm applied to McNemar only | nit | also applied to H3 lead-time tests |
| 7 | GBT seeds give identical models at this data size | nit | checked and stated; seeds still run |
| 8 | Pre-breach wording vs code (undetermined precedence) | nit | wording aligned |
| 9 | Precision wording ("labeled windows") | nit | wording fixed |
| 10 | `+inf` score mapped to the non-alarming end | nit | fixed, test added |
| 11 | RCAEval CAL-A/CAL-B reading of "position" ambiguous | nit | pinned before running |
| 12 | Chained tracker follows plan order, not time order | nit | sorted by start time |
| 13 | Small robustness gaps (NaN F1 in tables, unsorted delay, duplicate rows, caption wording) | nit | fixed |
