# Decision log

Each entry records a decision made without asking, its rationale, and how to reverse it.

## D1 — Host repository: `ayaan-kk/SIT-2` (2026-11-03)
The build session cannot create new repositories (account-level API writes are blocked), but it
has admin access to the existing private SIT repositories. SIT-2 is the most recent one, so v0.1
is built there. Its previous contents (the simulation-only tomography pipeline) moved unchanged to
`experimental/tomography/` with git history preserved. SIT-3 is untouched.
*Reverse:* create a new repository and push `main` to it; history moves with it.

## D2 — Branching (2026-11-03)
The session cannot change repository settings, and the repository's default branch is an
auto-generated `claude/...` branch. Work lands on `main` through one pull request per phase; after
each merge, the old default branch is fast-forwarded to `main` so the commits count on the
contribution graph today. *Owner action:* Settings → General → Default branch → `main`, then
delete the `claude/...` branch.

## D3 — Commit identity (2026-11-03)
Commits are authored as `Ayaan Khan <164173557+ayaan-kk@users.noreply.github.com>`, the GitHub
no-reply address tied to the account. This attributes commits to the account without exposing a
personal email once the repository is public. Commits carry a `Co-authored-by: Claude` trailer
because the code was written with an AI assistant; publisher policies also require this disclosure
in the paper (see `docs/RELEASE_CHECKLIST.md`).

## D4 — Scope (2026-11-03)
v0.1 is a single contribution: calibrated early warning of p95 latency SLO breaches. Interference
graphs, Pareto placement, fingerprinting and shadow-mode control are future work and stay in
`experimental/`.

## D5 — Packaging and license (2026-11-03)
Python ≥ 3.10, `src/` layout, core dependencies limited to NumPy and SciPy so the detector can be
embedded in a metrics pipeline. Evaluation extras (pandas, scikit-learn, matplotlib) are optional.
Apache-2.0 for its explicit patent grant; note this matters if a patent is filed (see
`docs/RELEASE_CHECKLIST.md`).

## D6 — Authorship (2026-11-03)
Paper authors: Ayaan Khan (first, corresponding) and Sreenishanth Yeturu (second), as instructed by
the project owner. Sreenishanth's affiliation, email and CRediT contribution statement are left as
marked placeholders for him to confirm; every author must approve the manuscript before
submission. Update (2026-11-04): the owner supplied both emails and Sreenishanth's affiliation
(askhan21@asu.edu; nyeturu2@illinois.edu, The Grainger College of Engineering, University of
Illinois Urbana-Champaign); they are in the v0.2 manuscript and the citation metadata. The CRediT
statement and both authors' approval remain.

## D7 — Venue (2026-11-04)
Submit the journal version to TMLR first ($0, open access, rolling submissions, double-blind,
evidence-over-novelty acceptance criteria); IEEE TNSM (traditional route) or JSys are the
fallbacks, and Cambridge open access was ruled out as a weak topical fit. The sourced comparison
is in `docs/VENUE.md`. The 4-page version (`paper/workshop/`) is written for a non-archival
workshop so it does not block the journal. *Reverse:* pick another row of `docs/VENUE.md`; the
paper sources keep venue-specific parts in `paper/tmlr/` and `paper/workshop/` only.

## D8 — Heavy work only between campaign runs (2026-11-04)
After the harness was found to disturb two TRAIN runs (deviation D7 in `docs/DEVIATIONS.md`),
every CPU-heavy step (evaluations, tests, document builds) runs only in the gaps between chunks
of campaign runs. This lengthens the build by the gap time but keeps every CAL-B, TEST, transfer
and replication run free of harness activity. *Reverse:* not applicable once the campaign ends.
