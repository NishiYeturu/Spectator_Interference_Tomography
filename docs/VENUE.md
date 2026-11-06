# Venue decision

Decided 2026-11-04 from a sourced survey of fees, scope, review criteria and timelines. Facts were
checked on the venues' own pages on 2026-11-03; re-check fees before submitting.

## Decision: TMLR first; IEEE TNSM or JSys as the fallback

| Rank | Venue | Cost to the author | Why |
|---|---|---|---|
| 1 | **Transactions on Machine Learning Research (TMLR)** | $0 at every stage ([policies](https://www.jmlr.org/tmlr/editorial-policies.html)) | Accepts work whose claims are supported by evidence and of interest to its readers; novelty is not required ([acceptance criteria](https://jmlr.org/tmlr/acceptance-criteria.html)). That matches a careful, pre-registered paper with a negative result allowed. Decisions target about 9 weeks ([FAQ](https://jmlr.org/tmlr/faq.html)). Sister journal of JMLR, legible to ML and quant-research readers. |
| 2 | **IEEE Transactions on Network and Service Management**, traditional (non-open-access) route | $0 up to 10 pages; $220/page from 11 to 16, waiver possible; open access would be $2,800 ([TNSM policies](https://www.comsoc.org/publications/journals/ieee-tnsm/policies-guidelines)) | Scope covers ML for anomaly prediction and service assurance. The accepted manuscript may be posted on arXiv ([IEEE posting policy](https://journals.ieeeauthorcenter.ieee.org/become-an-ieee-journal-author/publishing-ethics/guidelines-and-policies/post-publication-policies/)). |
| 3 | **Journal of Systems Research (JSys)** | $0, diamond open access ([policies](https://escholarship.org/uc/jsys/policies)) | Model serving is in scope; mandatory artifact review suits this repository. Next deadline 1 March 2027 ([call](https://www.jsys.org/cfp)). |
| 4 | IEEE TCC, or TPDS as the reach | $0 within 12 pages, $220/page beyond ([IEEE CS](https://www.computer.org/publications/author-resources/authors)) | Expect a GPU-scale evaluation; aim here after the GPU runbook (`scripts/gpu_experiment/`) has been executed. |

## Why not Cambridge University Press

ASU has a read-and-publish agreement that makes Cambridge open-access publishing free when the
corresponding author is at ASU ([agreement](https://www.cambridge.org/core/services/open-access-policies/read-and-publish-agreements/oa-agreement-arizona-state-university);
student eligibility is not stated, so confirm with the library before relying on it). The
plausible Cambridge titles (Data-Centric Engineering; Probability in the Engineering and
Informational Sciences) are weak topical fits for a systems-plus-ML paper and are little read by
the ML and systems audiences this work targets. Free publication in the wrong venue costs more in
visibility than TMLR's $0 in the right one.

## Why not ACM journals

ASU is not an ACM Open participant ([list](https://libraries.acm.org/acmopen/open-participants)),
and in 2026 ACM journals charge $950 (ACM member) to $1,450 per article
([ACM](https://www.acm.org/articles/pubs-newsletter/2025/blue-diamond-july-2025)). TOMPECS is a good
topical fit if that cost is acceptable later. ASU's open-access fund is currently used up
([ASU Library](https://lib.asu.edu/research/publish)).

## Rules that shape the plan

- **Authors are fixed at submission at TMLR**: no additions or removals afterwards. Emails and
  affiliations are filled in (Sreenishanth Yeturu: UIUC Grainger, nyeturu2@illinois.edu); confirm
  his CRediT roles and get both authors' approval,
  before submitting.
- **arXiv endorsement**: since 21 January 2026 an institutional email alone no longer qualifies a
  first-time submitter; a personal endorsement from an established arXiv author is required
  ([arXiv](https://blog.arxiv.org/2026/01/21/attention-authors-updated-endorsement-policy/)).
  Ask an ASU faculty member who publishes in cs.DC/cs.LG early.
- **AI-assistance disclosure**: no venue allows an AI tool as an author. TMLR allows LLMs as
  general-purpose assistive tools and holds authors fully responsible for the content
  ([TMLR editorial policies](https://www.jmlr.org/tmlr/editorial-policies.html), checked
  2026-11-04); it does not prescribe where to disclose, so the manuscript carries a short "Use of
  AI tools" statement. IEEE and ACM ask for a statement in the acknowledgments.
- **One venue at a time.** Keep any workshop version non-archival so TMLR stays possible.

## Re-check for v0.2 (2026-11-04, after the production-trace and GPU directives)

An outside venue survey supplied by the owner reached the same order (TMLR first; IEEE TCC or
TNSM once the systems evaluation is stronger). It was checked against the venues' pages today;
the decision stands: **v0.2 goes to TMLR.**

- **TMLR**, unchanged: "TMLR imposes no fees or payments to authors, reviewers, action editors, or
  editors-in-chief"; open, double-blind review; arXiv preprints and non-archival workshops are
  allowed prior dissemination ([editorial policies](https://www.jmlr.org/tmlr/editorial-policies.html)).
  The v0.2 main text may exceed 12 pages; TMLR then allows a longer review period
  (`paper/check_pages.py` records the rule).
- **IEEE TNSM**, unchanged: free up to 10 two-column pages including references and biographies;
  US$220 per page from 11 to 16; waivers for academic authors without funding must be requested
  within 30 days of acceptance; open access US$2,800 in 2026
  ([TNSM policies](https://www.comsoc.org/publications/journals/ieee-tnsm/policies-guidelines)).
  A TNSM version means cutting the final v0.2 preprint (32 pages; main text 15) to 10 pages, with
  the rest as supplementary material.
- **IEEE TCC and TPDS**: 12 formatted pages, then "$220 per page"
  ([IEEE CS author page](https://www.computer.org/publications/author-resources/authors)); an
  older Computer Society policy PDF, in effect from 2018, says $200
  ([MOPC policy](https://ieeecs-media.computer.org/assets/pdf/MOPC_policy.pdf)), so the current page
  governs. Still conditional on an executed GPU evaluation, which this project has not run.
- **Added to the list:** *Performance Evaluation* (Elsevier), the closest scope match (performance
  measurement, monitoring, quantile statistics), and the *Journal of Network and Systems
  Management* (Springer). Both are hybrid journals whose subscription route normally has no
  article charge. Neither fee schedule was verified today: check the Guide for Authors before
  choosing either.
- **ASU support**, re-checked: the library lists a Cambridge University Press agreement; the OA
  Publishing Fund is "fully expended"; IEEE, Elsevier and Springer are not listed
  ([ASU Library](https://lib.asu.edu/research/publish)).
- **"Under review" header.** `paper/pdf/sit-tmlr.pdf` and `sit-v2-tmlr.pdf` print "Under review as
  submission to TMLR" because the TMLR template prints it on every anonymous build. It does not
  mean the paper has been submitted, and this project has not submitted it anywhere. Share
  `sit-v2-preprint.pdf` (or v0.1's `sit-preprint.pdf`), which has no such header. Once the paper is actually submitted to TMLR, the one-venue-at-a-time rule above
  applies until a decision or a withdrawal.
