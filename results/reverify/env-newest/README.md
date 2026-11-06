# Re-runs with the newest libraries

The same re-runs as `results/reverify/rerun_*.json` and the independent Campaign B check
(`campaign_b.json`), made on the authoring machine in a second software environment: Python
3.13 with numpy 2.5.4, pandas 3.1.1, scipy 1.18.1, scikit-learn 1.9.1 and pyarrow 26.0.1 (the
versions GitHub's runners installed on 2026-11-06), instead of the authoring environment
(`requirements-authoring.txt`: numpy 2.5.3, pandas 3.0.5). The re-runs were repeated on
2026-11-06 after the review passes had added macros and tables to the manuscript, so that every
record compares all of them (finding N48, `docs/REMEDIATION.md`); every per-file result is as before. They were
repeated again in the final pass (2026-11-06), after Study P4 added macros and tables, and P4's
registered pipeline was added as a fifth re-run (from the local extract of the one-year trace).

| Re-run | Files | Every decision and count | Every reported number (1,489 macros, 35 tables) |
|---|---|---|---|
| Campaign B from raw logs | 9 identical, 1 close, 3 floats differ | same | same |
| FreeInference from raw data | 22 identical, 4 equal, 1 close | same | same |
| BurstGPT from raw data | 14 identical, 2 equal, 1 close | same | same |
| Coding agent from raw data | 14 identical, 2 equal, 1 close | same | same |
| One-year trace (P4) from the extract | 31 identical, 6 equal, 1 close | same | same |

"equal" is the same content in different bytes (parquet metadata), "close" every float within a
relative 1e-9. Campaign B's float differences come from CSV parsing: pandas 3.0.5's default
parser is one unit in the last place off for about 6% of the testbed's epoch times (2.4e-7 s),
and pandas 3.1 parses them exactly, so window p95s move by up to 4.3e-7 s and the registered
z-score, whose standard deviation sits at its 1e-6 floor, amplifies that into score changes up to
1.5 (finding N42, `docs/REMEDIATION.md`). The independent recomputation parses the times
exactly and gives the same result in both environments (`campaign_b.json`).
