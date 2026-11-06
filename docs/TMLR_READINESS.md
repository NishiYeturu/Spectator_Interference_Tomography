# TMLR readiness, checked against TMLR's current pages (2026-11-06)

Sources read today: the [TMLR FAQ](https://jmlr.org/tmlr/faq.html) and
[Submission Guidelines and Editorial Policies](https://www.jmlr.org/tmlr/editorial-policies.html).
This is a check of the manuscript (`paper/v2/`, anonymous build `paper/build/sit-v2-tmlr.pdf`)
by the AI system that wrote it; it is not a prediction of the editors' decision, and nothing here
promises acceptance.

## 1. Requirements and where the submission stands

| TMLR requirement (quoted or paraphrased from the pages above) | Status | Evidence / what is left |
|---|---|---|
| "Are the claims made in the submission supported by accurate, convincing and clear evidence?" | Prepared, not verified by a person | Every number is generated from committed results (`experiments/make_tables_v2.py`); claims are scoped (registered vs post hoc, within-trace vs new day). A person must check the claims against the evidence (`docs/SIGNOFF.md` part B). |
| "Would at least some individuals in TMLR's audience be interested in knowing the findings?" | Plausible | A registered null across five sources with a calibrated-monitoring contribution; the authors judge |
| Double-blind: author identities withheld | Prepared | Anonymous build, `scripts/release/anonymity_scan.py`; hand check still required (`docs/AUTHOR_CHECKLIST.md` section 6). The name SIT and the public repository could identify the authors if posted earlier under that name. |
| AI use: "authors mention explicitly in their submission that they have used this tool ... as a footnote on the first page" | Done | First-page footnote and the "Use of AI Tools" section; updated today to say the AI also designed the fourth production study |
| "our expectation is that the ideas, claims and results found in submissions are human-sourced, not produced by such tools" | **Not met as the record stands** | The central idea predates the AI sessions (first author's earlier project), but the specific claims, theorems and results were produced by the AI under direction (`docs/CONTRIBUTION_RECORD.md`). Rewording cannot fix this. The authors must verify and re-derive what they put their names to, or ask the editors whether this degree of AI involvement is acceptable before submitting. |
| "LLMs are not eligible for authorship"; "authors are fully responsible for content" | Met in form | The AI is not listed; responsibility requires the sign-off of `docs/SIGNOFF.md` |
| Authorship: each author made "a substantial intellectual contribution", "contributed to drafting or revising the submission", and takes "full responsibility" | **Unverified for both authors** | The record shows the first author's idea and direction but not his drafting or revising; it shows no contribution by the second author. Each author confirms the three criteria in `docs/SIGNOFF.md` part A, or the author list changes before submission ("No authors may be added or removed after submission. There are no exceptions to this policy.") |
| No expanded conference papers; no reuse of the authors' own prior text, figures or results; preprints allowed | To confirm | v0.1 (`paper/tmlr/`) is this project's earlier manuscript. If it or the first author's earlier SIT project was published anywhere archival, check the reuse rule; an arXiv preprint is allowed |
| Broader Impact Statement (optional unless there is potential for harm) | Present | `paper/sections/impact.tex` |
| Supplementary material: "a video presentation or code" | Prepared | Anonymized supplement script (`scripts/release/anonymous_supplement.sh`); rebuild it after today's changes |
| Length | No limit stated on the policy page | 45 pages in all; the main text runs to page 19 (`paper/check_pages.py`), up from 14 before Study P4; the authors may want to move exploratory paragraphs to the appendix |

## 2. What changed today that matters for the editors

- A fourth production study (P4), registered before its held-out days were read, with a
  day-level estimand; one unplanned interim read during its TEST run (D1), a wording correction
  (D2) and details of the development reads (D3) are disclosed.
- Three AI review passes found that the first write-up of P4 overstated it (development window
  sizes reported as TEST ones, a biased crossing-order analysis, an unreported data shift, a
  false claim about matched configurations, chance-level forecasters); all are corrected.
- The paper's earlier statement that the one-year trace was unreleased is corrected.
- The primary table is readable at full size; two figures from real data; a shorter title; a
  plainer abstract.

## 3. Risks an editor or reviewer is likely to raise

1. **AI provenance** (above). The largest risk; it is a policy question, not a technical one.
2. **Registration evidence**: all timestamps come from the project's own repository; a reviewer
   cannot verify them from an anonymous supplement (`docs/AUTHOR_CHECKLIST.md` section 6a).
3. **The one-year trace's limits**, found by the final AI review pass and now in the paper: both
   forecasters were at chance level on the streams holding most episodes, so the registered null
   says little about the spread; up to 57% of a stream's TEST requests have no TTFT; the day-level
   bound (9.6 against 10) needs exchangeable days and fails the 0.95-SLO sensitivity analysis; and
   the most interesting result, the spread-only detector in the busiest stream, is exploratory.
4. **No GPU experiment**: the paper says so; the prepared pilot is not registered and not run.
5. **Length and density**: much of the paper is protocol detail; the appendices carry most of it.

## 4. Decision

Not ready to submit until the authors complete `docs/SIGNOFF.md` and `docs/AUTHOR_CHECKLIST.md`.
Nothing technical blocks a submission; the open items are the authors' own verification, the
authorship criteria and the AI-provenance question, which only the authors (and, if they ask,
the editors) can settle.
