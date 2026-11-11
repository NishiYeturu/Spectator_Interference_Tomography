# Quality gates

A result is released only when every gate below passes. A gate that fails sends the work back,
and the fix is recorded. **No gate looks at which arm wins.** Gates on the size or direction of an
effect would turn the study into a search for a favourable result, so there are none.

| Gate | Pass condition | If it fails |
|---|---|---|
| G1 Tests | Every test passes from a clean checkout | Fix the code, rerun every affected run |
| G2 Upstream parity | Synchronous, zero-delay solve rate within the Wilson interval of upstream's own evaluation on the same level | Debug the executor before any campaign run |
| G3 Frozen protocol | `docs/PROTOCOL.md` unchanged since tag `t2-protocol-frozen` except dated entries under Deviations, all made before the first test-seed run | Stop; a post-hoc change is reported as exploratory |
| G4 Completeness | Every arm in the protocol has a saved run on every level and regime, with seed, settings and runtime logged | Run the missing arms; nothing is analysed with holes |
| G5 Precision | Pooled 95% interval half-width of every primary contrast at most 4 points | Add one more block of 128 episodes per arm on the next test seed (2001, then 2002), for every arm and level, never selectively; at most two extra blocks; report the final width either way |
| G6 Provenance | Every number in a document is produced by `analyze.py`, and the table hashes match `provenance.json` | Regenerate; hand-typed numbers are removed |
| G7 Reproducibility | One randomly chosen run, rerun from scratch, gives byte-identical saved arrays | Find the source of non-determinism and fix it |
| G8 Claims | Every claim in the manuscript traces to a table row or a cited, verified source; no "first", "novel" or "state of the art" without a verified basis | Rewrite the claim |
| G9 Independent review | A reviewer that has not seen the reasoning checks statistics, claims and code; every blocking or major finding is fixed or rebutted with evidence | Fix, then review again |
| G10 Citations | Every bibliography entry checked against the fetched source; no field marked UNVERIFIED | Verify or remove |

G5 was narrowed before any test-seed run: one extra block at most, for the fixed schedules and
the four primary trigger arms (see the protocol's deviations for the reason).
