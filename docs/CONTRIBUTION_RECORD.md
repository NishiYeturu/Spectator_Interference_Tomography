# Who did what: the record as it stands

Written 2026-11-06 by the AI system (Claude) that did most of the work, from the records it can
see: this repository's history, the session transcripts and the first author's earlier project
materials that were shown to it. It describes; it does not assign credit. **The authors write
the contribution statement themselves** (`docs/AUTHOR_CHECKLIST.md` section 1), and where this
record is silent or wrong, theirs prevails. Nothing here may be copied into the paper as a claim
about a person's work without that person confirming it.

## 1. What the record shows the people did

**First author (Ayaan Khan).**
- **The research idea predates this repository.** Materials from the first author's earlier SIT
  project (March-April 2026, before any commit here) already describe "pre-tail detection": that
  widening of the p75-p90 latency spread precedes breaches of a tail-latency guarantee. That idea
  is what this project tests. The record does not show how the idea arose in that earlier project
  or who else took part; the authors should say.
- **Direction.** Every phase began with the first author's request or directive: the initial
  build request, the research and remediation directives, the instruction to commit from his own
  account, and the final directive of 2026-11-06. Several directives set substantive scientific
  requirements that shaped the studies (independent production traces, registered analyses,
  matched false-alarm rates, estimands with days as units, GPU validation only with
  authorization). Whether those texts were written with AI help is not in the record.
- **Reviews.** He obtained the external reviews and passed them on. Their authorship (human or
  AI) is not stated in the record; they are not treated here as human peer review.
- **Authorship decisions.** He named the venue and the second author.

**Second author (Sreenishanth Yeturu, UIUC).** The record available to the AI shows no
contribution by the second author: no commit, review or message in these sessions. That is a gap
in what the AI can see, not a finding about the person. The second author states his own
contribution, or the authors reconsider the author list (TMLR does not allow changes after
submission).

**Nobody yet** has independently checked the proofs, the statistics or the code, or rerun an
experiment, as `docs/AUTHOR_CHECKLIST.md` sections 3-4 require.

## 2. What the AI system did

Under the first author's direction, in these sessions: wrote nearly all code (library,
detectors, calibration, evaluation, testbed harness, production-trace adapters, reverification);
designed and ran the CPU testbed campaigns; designed, registered and ran the production-trace
studies, including Study P4 (found the public one-year trace, designed the study and its
day-level analysis, registered it, read the TEST days once); formulated and proved the
theorems and propositions as written (`docs/PROOFS_V2.md`); drafted every protocol, report and
the manuscript; carried out the audit remediation; and reviewed its own work in passes that are
not independent review. Commits made by the AI carry the trailer
`Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>` and a link to the session.

## 3. What this means for TMLR

TMLR's FAQ: "our expectation is that the ideas, claims and results found in submissions are
human-sourced, not produced by such tools", and AI use must be stated "as a footnote on the first
page" ([TMLR FAQ](https://jmlr.org/tmlr/faq.html)). On this record, the central idea is the first
author's (from earlier work), while the specific claims, theorems and results were produced by
the AI under his direction. Rewording cannot change that. What can: the authors check and
re-derive the theorems, rerun the key analyses, check each claim against the evidence and
rewrite in their own words what they stand behind (`docs/SIGNOFF.md` structures this), keep the
first-page footnote and the "Use of AI tools" section exact, and, if unsure, ask the editors
before submitting. Until then the AI-use footnote must not be softened.

## 4. The production-platform phase (2026-11-06 to 2026-11-07)

Added on 2026-11-07 by the same AI system, on the same terms as above (it describes; it does not
assign credit). Review 12 (internal AI review) found that this record did not cover the phase.

**What the record shows the owner (Ayaan Khan) did.** He wrote and issued the directive for the
phase (a long text in 32 parts, sent in the session; it is not in the repository, and the owner
can provide it). It set the requirements the platform was built to, among them: turn SIT into a
streaming monitoring service with SLOs, multiwindow burn-rate alerting, an incident workflow and
OpenTelemetry; deploy it on Kubernetes, with cloud infrastructure validated but not applied
without his authorization and a budget; automatic remediation that is bounded, auditable,
dry-run first and enabled only after controlled validation and explicit authorization; sixteen
named failure drills with machine-generated timelines and no hand-written logs; operational
ownership (runbooks, backups with a tested restore, reliability reviews); a GPU study only on
real hardware; security scanning, CI/CD and a paper revision only after the engineering was
verified; an internal review board of twelve roles with a final adversarial acceptance review;
no fabricated results, deployments, incidents or uptime; commits from his own account with the
AI's assistance disclosed; and portfolio material that names roles, not employers. He did not
write code in this phase, run the cluster, or run a drill or a measurement himself; the record
shows no review of the work by him yet.

**What the AI system did.** Under that directive: wrote the code of `src/sit/ops`, `deploy/` and
`scripts/` and their tests; deployed and operated the local cluster; ran the drills, the
benchmarks, the inference knee and experiment E1; ran the internal AI review board (the reviewers
are AI agents it started; their recommendations, such as the third benchmark harness, the loop-lag
and GC metrics and the target-naming authorizations, are theirs, adopted by the AI system); found
and fixed the defects in `docs/AUDIT_V3.md`; and drafted every document of the phase, the portfolio
included. Every commit of the phase carries the AI co-author trailer.

**What this means for the portfolio.** The owner's part is the research question, the
requirements and the direction; the portfolio's verbs ("directed", "set the requirements") say
that. A part becomes his to describe as built or measured by him when he has rebuilt, rerun or
changed it himself, as `docs/portfolio/VERIFICATION_PLAN.md` sets out, and recorded it here with
the commit.
