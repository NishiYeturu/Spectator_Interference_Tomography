# What the authors must do before submitting v0.2

These items cannot be done by the AI system that built and remediated the project, because they
need a person's judgement, a signature, money, hardware or a decision that belongs to the authors.
**Start with `docs/SIGNOFF.md`** (added 2026-11-06), which turns sections 1-4 into rows to
complete and initial, and read `docs/TMLR_READINESS.md` (TMLR's current requirements, checked the
same day) and `docs/CONTRIBUTION_RECORD.md` (who did what, as the record shows).
Everything that could be prepared has been (`docs/REMEDIATION.md` lists it). Each item says what
to do, where to look, and what counts as done. Tick an item only when it is true.

## 1. Authorship and contributions

- [ ] **Confirm the author list and order** in `paper/v2/main.tex` (named build), `CITATION.cff`,
  `.zenodo.json` and `pyproject.toml`. TMLR does not allow adding or removing authors after
  submission.
- [ ] **Check TMLR's authorship criteria for each author**: a substantial intellectual
  contribution, a part in drafting or revising the submission, and full responsibility for all of
  it ([editorial policies](https://www.jmlr.org/tmlr/editorial-policies.html)). The record shows
  no contribution yet by the second author (`docs/CONTRIBUTION_RECORD.md`).
- [ ] **Write the contribution statement yourselves** (CRediT roles: conceptualization,
  methodology, software, investigation, formal analysis, writing, supervision). It must say
  truthfully what each author did and what the AI system did; do not let the AI draft claims about
  your own contributions.
- [ ] **Both authors approve the manuscript in writing** (an email to each other is enough),
  after items 2-5.

## 2. TMLR's policy on AI tools

TMLR allows LLMs, requires their use to be mentioned "as a footnote on the first page", holds the
authors responsible, and states that "our expectation is that the ideas, claims and results found
in submissions are human-sourced, not produced by such tools" ([TMLR FAQ](https://jmlr.org/tmlr/faq.html);
[editorial policies](https://www.jmlr.org/tmlr/editorial-policies.html)).

- [ ] **Decide whether the project meets TMLR's expectation, and act on it.** Here an AI system
  wrote most of the code, ran the experiments and drafted the protocols, proofs and text from your
  study specification (`paper/v2/sections/ai_use.tex`). The research question and the study design
  are yours; the claims and results, as written, were drafted by the AI. To make them yours: rerun
  the key analyses (item 5), check every claim in the abstract, introduction and conclusion against
  the results, and rewrite in your own words what you stand behind. If you are unsure whether the
  AI's role is acceptable, ask the TMLR editors before submitting. **This is the main
  publication-governance risk of the submission.**
- [ ] **Keep the first-page footnote and the "Use of AI Tools" section accurate.** Both exist
  (`paper/v2/sections/01_intro.tex`, `ai_use.tex`). Replace the last sentence of `ai_use.tex` as
  its comment says only once you have reviewed all code, data and text yourselves.

## 3. Independent human review

The remediation's five review passes (mathematics, statistics, systems, experimental design, a
skeptical referee) and all earlier reviews were done by AI instances. They are not independent
human review, however many there were.

- [ ] **Mathematics.** A person with a background in probability or online learning checks line
  by line: Lemma 1, Theorem 1 and its sharper form, Propositions 2-6 (variable delays,
  tightness, the block corollary, speed, and the corrected run bounds `H + ceil(...)`),
  Proposition 7 (one-parameter paths), the two-factor counterexample and Proposition 8 (mixtures):
  `docs/PROOFS_V2.md` sections 2-9, paper section 5 and appendix A; the checks that exist are in
  `docs/MATH_VERIFICATION.md`. Done when that person has signed off or the corrections they asked
  for are made.
- [ ] **Statistics.** A statistician reviews the registered analyses and their wording ("a
  10-point gain is excluded under ..."), the dependence-aware bounds and their coverage simulation,
  the z-score correction, and the multiplicity families: `docs/STATS_VERIFICATION.md`, paper
  sections 6-8 and appendix C.
- [ ] **Code.** At least one author reads and can explain the paths every result depends on:
  `src/sit/calibrate.py`, `detector.py`, `labels.py`, `windows.py`, `baselines.py`;
  `experiments/evaluate.py`, `stats.py`, `campaign_b.py`, `production/analyze.py`.

## 4. Reproduce the results yourselves

- [ ] On a machine of your own, in a fresh environment:
  `python -m pip install -e ".[dev,eval,testbed]"`, then `python scripts/verify_all.py`
  (about 1.5 hours on 2 CPUs with the raw traces downloaded, `make data`; logs in `docs/logs/`).
  With `requirements-authoring.txt` on Python 3.13 expect level "close"; with the newest
  libraries, level "decisions" (`docs/REMEDIATION.md`, finding N42). For the dependency-floor
  check, build a Python 3.10 environment from `requirements-floors.txt` and name it in
  `SIT_FLOORS_PYTHON`; without network access, `citations-resolve` is unavailable. Done when the
  summary shows no failed check, or every failure is understood and recorded.
- [ ] Re-run at least Campaign B from its raw logs (`python -m experiments.reverify.rerun
  campaign-b`) and one production trace from raw data (`make data`, then
  `python -m experiments.reverify.rerun freeinference`), and read the outputs.

## 4a. Study P4 (added 2026-11-06)

- [ ] Read `docs/PROTOCOL_P4.md`, including deviations D1 (an interim read during the TEST run)
  and D2 (a wording correction), and decide whether the paper's account of them is enough.
- [ ] Re-run P4 from raw data on your machine (`python -m experiments.production.chutes extract
  --dev`, `--test`, then the commands of the protocol's section 5); the extraction reads about
  100 million rows' worth of four columns over HTTP. Compare with
  `data/production/chutes/files_*.sha256` and the committed results.
- [ ] Decide whether the day-level result (9.6 points against a 10-point margin) should be called
  a conclusion, as registered, or described as borderline in the abstract as well.

## 5. Data terms and ethics

- [ ] Confirm each dataset's terms allow the use and the redistribution of derived tables
  (`docs/DATASETS.md`): FreeInference and BurstGPT CC BY 4.0; the coding-agent trace's repository
  license; GenTD26 "for research or study purpose" with no license file (derived tables only are
  committed); the one-year serving trace CC BY 4.0 (derived results only are committed); RCAEval MIT / CC BY 4.0; the 2023 LLM inference traces CC BY 4.0.
- [ ] Confirm that no data used contains personal data beyond what the publishers released
  (the paper's impact statement says the traces contain none).

## 6. Anonymity of the submission

- [ ] Build: `make -C paper v2` (anonymous PDF) and `scripts/release/anonymous_supplement.sh`
  (anonymized code and data, about 74 MB; TMLR's limit is 100 MB, PDF or ZIP).
- [ ] Run `python scripts/release/anonymity_scan.py --zip paper/build/sit-v2-supplement.zip`. It
  must report no identifying string; then read its "review" list (home-directory paths of the
  build machine, dataset links) and decide.
- [ ] **Open the PDF and the archive by hand** and look for names, emails, affiliations, the real
  repository link, identifying images and first-person self-citations. A clean scan is necessary,
  not sufficient. The supplement carries no git history; if you use an anonymized repository
  mirror instead, it must hide the commit history too.
- [ ] Do not link the submission to a named version (a preprint may be posted, but not linked
  from the submission).
- [ ] The library's name, SIT, and the phrase "the first study" for Campaign A can point a reviewer
  to an earlier public version if one was posted under that name. If an earlier preprint or public
  repository used "SIT", decide whether to rename the method in the submission (added 2026-11-06,
  review E anonymity notes).
- [ ] The anonymous build prints registration times in UTC and omits commit hashes; the named
  preprint shows the hashes. Check both builds after any edit to `06_evidence.tex`.
- [ ] The supplement's run manifests and logs keep the build machine's paths (for example
  `/home/claude/...`); they identify the environment, not a person. Decide whether to keep them.

## 6a. Registration records a reviewer can verify (added 2026-11-06, review E, W8)

- [ ] Every registration time in the paper rests on commits in the project's own repository and the
  repository host's receive times, all produced by the same system. A reviewer cannot verify them
  from the anonymized supplement, which has no git history. Options, none retroactive: deposit the
  protocols and the push log with a third-party timestamp (for example an OSF registration or a
  trusted timestamping service) now, and say in the paper that the deposit post-dates the
  analyses; or let the action editor see the repository's history under confidentiality. Do not
  describe any later deposit as a pre-registration.

## 7. The GPU study (optional; needs authorization)

- [ ] Decide whether to run it. Nothing in the paper depends on it, and the paper says it was not
  run. The smallest useful study (`docs/PROTOCOL_GPU_PILOT.md`, a draft, NOT REGISTERED and NOT
  EXECUTED) needs one 24 GB-class GPU for about 7.5 GPU-hours, roughly $8-30, and would be
  descriptive. If yes: authorize the spend, freeze and commit the protocol before any run, then
  follow `docs/GPU_EXPERIMENT.md`.

## 8. Publication steps (owner only)

- [ ] Review and merge PR #11 (the AI session may not merge it).
- [ ] The legal, repository and release steps in `docs/RELEASE_CHECKLIST.md` (disclosure dates and
  patent decision first, then tag, release, public repository, DOI, arXiv endorsement).
- [ ] Re-run the novelty search within a month of submission (`docs/NOVELTY.md`) and
  `make verify-refs`.
- [ ] Fill the acknowledgments (`paper/v2/sections/acknowledgments.tex`: funding, people).
