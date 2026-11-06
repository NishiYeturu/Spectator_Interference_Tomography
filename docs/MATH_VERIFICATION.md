# Mathematical verification report (v0.2 remediation)

Artifact E of the remediation. Every check below was done by an AI system (the one that wrote the
proofs, and separate AI review instances briefed with the files). None of it is independent human
verification; `docs/AUTHOR_CHECKLIST.md` section 3 lists what a specialist should read.

Statements are in `paper/v2/sections/05_theory.tex` and `A_proofs.tex`; the long-form proofs are in
`docs/PROOFS_V2.md`.

## 1. What is claimed, and how each claim is checked

| Statement | Proof | Machine checks | Status |
|---|---|---|---|
| G1 split conformal, G2 PAC (standard) | `A_proofs.tex` (argument now inline, no longer deferred to v0.1) | `tests/test_calibrate.py`, `tests/test_calibration_edges.py` (+inf calibration scores ranked at the top, review A8) | Standard results; implementation fixed for +inf (0733d6f) |
| Theorem 1 (range lemma; signed long-run bound) | `A_proofs.tex`, `PROOFS_V2.md` | `tests/test_tracker_adversarial.py` (property tests, adversarial labels, NaN/inf scores, variable delays, up to 400 windows); `tests/test_theory_exhaustive.py` (every sequence up to 5-10 windows) | Holds in exact arithmetic; checked |
| Prop. delays (variable, out of order, lost labels) | same | same, with lost and reordered labels | Holds for the applied labels; lost labels that correlate with alarms are not controlled (stated, review E-W7) |
| Prop. tightness, implemented start, block bound | same | exhaustive and adversarial tests; block constant attained to within alpha (review A4's 54.95 against 55) | Holds; start-dependent constants stated (review A6) |
| Prop. speed: storms `H + ceil(x)`, silences `H + ceil(y)` | same | attaining sequences tested; exhaustive enumeration | Holds in exact arithmetic (57 and 1,099 at the defaults); floating point can add one window (review A3) |
| Prop. 7: one strictly monotone path, exact spread adds nothing | `PROOFS_V2.md` | `tests/test_spread_theory.py` (two-factor counterexample; non-monotone path) | Holds as stated; "strictly" now in every summary (review A7) |
| Two-factor counterexample | `05_theory.tex` | `tests/test_spread_theory.py` | Checked |
| Efficiency by direction (Bahadur) | `A_proofs.tex` | `experiments/theory_v2.py` (asymptotic and Monte Carlo at n = 50), `results/theory/efficiency_v2.csv` | Scale 0.0-3.7%, location 24-63% (review A1) |
| Prop. 8: slow subpopulation hides a body stretch | `PROOFS_V2.md` | `tests/test_mixture.py` | Condition corrected: no stretched mass above the current p95 (review A7) |

## 2. Findings of the mathematics review (review A) and their resolution

| ID | Finding | Resolution | Evidence |
|---|---|---|---|
| A1 | The 0.0-3.7% efficiency figure covers scale changes only; location changes gain 24-63% | Efficiency reported by direction (new table); abstract, discussion and conclusion no longer say theory explains the null | `experiments/theory_v2.py`; `paper/generated/v2_efficiency.tex`; commit 3b4cba0, 2e02305 |
| A2 | Wang & Hyndman (2024) Corollary 1 is the closest prior single-sequence stale-feedback bound; Szabadvary (2024) misdescribed | Credited in the theory section, related work, appendix and proof notes; novelty narrowed; Szabadvary described as per-horizon ACI | 2e02305, a524a77 |
| A3a | Floating-point accumulation lets a silence reach 1,100 (exact: 1,099) | Statements made in exact arithmetic with the floating-point note; implementation unchanged so the registered pipeline's path is unchanged | `05_theory.tex`, `A_proofs.tex`, `PROOFS_V2.md` |
| A3b | Degenerate CAL-B span with large scores breaks the tracker; `tracking_bound` divides by zero | Span floor relative to the scores' magnitude; `tracking_bound` returns inf for a zero step; no committed result affected (checked: every degenerate committed range is 1e-9 with abs(tau) < 1) | `tests/test_calibration_edges.py` (3 of 4 tests fail before 0733d6f) |
| A4 | Intro claimed the sharpened constant for every block | Block constant `(B/eta + H + 1)/K` stated separately | `01_intro.tex`, `05_theory.tex` |
| A5 | "Noisier over-alarms only briefly" does not follow | Restricted to shifts across most of the range; equal cumulative excess and deficit stated for moderate shifts | `05_theory.tex` |
| A6 | 42.25 needs >= 19 CAL-B normal windows; lower side vacuous until K = 1,005 | Conditions and both sides stated (50.25 with fewer windows; 755 with the implemented start) | `05_theory.tex`, `A_proofs.tex` |
| A7 | Overlap is not the condition for the p95 to move; summaries dropped "strictly" | Mass-above-p95 condition; "strictly" restored | `05_theory.tex`, `PROOFS_V2.md` |
| A8 | G1 fails for exchangeable scores with +inf atoms (calibration dropped them) | +inf kept and ranked at the top | `tests/test_calibration_edges.py`; 0733d6f |
| A9 | "None alarms afterwards" is false | Corrected: alarms recur at rate alpha but no longer depend on the score | `PROOFS_V2.md` |
| A10 | "Determined" requires a finite p95 in the code; storm check used a superseded formula | Algorithm 1 and Section 3 define determined with a finite p95; `experiments/reliability.py` uses `H + ceil(x)` on normal windows (storm mean longest run 20.2) | 0733d6f, 2e02305 |

## 3. What remains for a human specialist

- Whether the remaining extensions (label-selected and lost feedback, variable delays, the
  asymmetric and implemented-start constants, the block bound, the storm and silence bounds) are
  already known; the paper says they may be folklore.
- A line-by-line reading of `docs/PROOFS_V2.md` against the code's order of operations
  (`src/sit/calibrate.py`, `src/sit/detector.py`).
- Whether the efficiency calculation's model set (five latency models) is representative.
