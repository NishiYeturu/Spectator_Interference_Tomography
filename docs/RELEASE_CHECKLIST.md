# Release checklist (owner actions, in order)

Items marked **legal** are not engineering decisions; confirm them with a qualified person. The
authors' verification items for the v0.2 submission (proofs, statistics, reproduction, CRediT,
TMLR's AI policy, anonymity) are collected in `docs/AUTHOR_CHECKLIST.md`; this list keeps the
release and repository steps.

## A. Before anything becomes public

1. **Establish the first public disclosure date of SIT (legal).** Collect the dates of the
   science-fair presentations (AzSEF/ISEF), posters, slides, abstracts, social-media posts and any
   public repository. In the US, an inventor's own public disclosure starts a one-year window for
   filing a patent application; many other countries have no grace period at all. What counts as a
   disclosure, and what it covered, is a legal question: confirm with a patent attorney or the ASU
   law school's IP clinic before relying on any date.
2. **Decide whether to file a provisional patent application (legal).** If yes, file it before
   steps 3-6. Note that the repository is licensed Apache-2.0, which includes an explicit patent
   license to users of the code; discuss with the attorney whether that fits the patent plan before
   the repository becomes public.
3. **Confirm authorship.** Sreenishanth Yeturu (The Grainger College of Engineering, University
   of Illinois Urbana-Champaign; nyeturu2@illinois.edu) is listed as second author. Both
   authors' emails and affiliations are filled in the v0.2 manuscript (`paper/v2/main.tex`),
   `CITATION.cff`, `.zenodo.json` and `pyproject.toml`. Confirm his contribution statement
   (CRediT roles), and get both authors' written approval of the manuscript. TMLR does not allow
   adding or removing authors after submission.
4. **Fill the remaining placeholders:** the acknowledgments (`paper/v2/sections/acknowledgments.tex`
   for v0.2; v0.1's `paper/sections/acknowledgments.tex` is kept as it was) and the repository
   URL once it is public. The v0.1 record (`paper/tmlr/main.tex`) keeps its placeholders
   unchanged.

## B. Repository

5. **Rename and clean up the repository (optional).** Settings → General: rename `SIT-2` to a
   descriptive name (for example `sit`), set the default branch to `main`, then delete the
   auto-generated `claude/sit-interference-tomography-aXymH` branch. (This build session could not
   change repository settings.)
5b. **Tag and release v0.1.0** (the build session may not create tags or releases). On GitHub:
   Releases → Draft a new release → Choose a tag: `v0.1.0`, target `main` → title `SIT v0.1.0` →
   attach the four files in `paper/pdf/` (checksums in `paper/pdf/SHA256SUMS`) → Publish. The
   release notes are in `docs/FINAL_REPORT.md` (evidence section) and `CHANGELOG.md`.
6. **Turn on "Include private contributions"** in your GitHub profile settings now, so commits in
   this private repository count on the contribution graph before it is public.
7. **Make the repository public** only after A1-A3. Then add the description and topics
   (`tail-latency`, `conformal-prediction`, `llm-serving`, `slo`, `anomaly-detection`).
8. **Archive the data and code with a DOI.** Create a Zenodo deposit of the tagged release
   (`.zenodo.json` is provided) and add the DOI badge to the README.

## C. Paper

9. **arXiv endorsement.** Since January 2026 an institutional email alone no longer qualifies a
   first-time submitter; you need a personal endorsement from an established arXiv author in the
   category. Ask an ASU faculty member who publishes in cs.DC or cs.LG early (for example a
   professor you already work with, who can then point you to the right endorser).
10. **Post the preprint** (`make -C paper v2-arxiv` builds the v0.2 source bundle, committed as
    `paper/pdf/sit-v2-arxiv.tar.gz`; `make -C paper arxiv` builds v0.1's; arXiv wants the LaTeX
    source, not only the PDF; primary category cs.DC or cs.PF, cross-list cs.LG). The preprint
    links to the repository, so make it public first (item 7).
11. **Submit to TMLR** (anonymous build of v0.2: `make -C paper v2`, which writes
    `paper/build/sit-v2-tmlr.pdf` with the repository link replaced by "[anonymized for review]";
    the named preprint is `make -C paper v2-preprint`). TMLR review is double-blind. For the code,
    either upload the anonymized archive that `scripts/release/anonymous_supplement.sh` builds
    from the committed tree (it drops the files written for the authors, replaces names, emails,
    affiliations and the repository name, and refuses to write the archive if any remain), or
    make an anonymized mirror of the repository with an anonymizing GitHub mirror service and put
    its link in the review branch of `\repourl` in `paper/v2/main.tex`. Either way, open the PDF
    and the archive and check them by hand for names, emails, affiliations and the real
    repository URL; a mirror must also hide the git history (commit names and emails). Keep the
    AI-assistance statement ("Use of AI tools" after the broader impact statement) and the
    first-page footnote: TMLR allows LLMs, requires their use to be mentioned "as a footnote on
    the first page", holds the authors responsible, and expects "the ideas, claims and results
    found in submissions" to be "human-sourced, not produced by such tools"
    ([TMLR FAQ](https://jmlr.org/tmlr/faq.html); [editorial
    policies](https://www.jmlr.org/tmlr/editorial-policies.html)). In this project an AI system
    ran the experiments and drafted the claims, so before submitting, the authors must make the
    claims and results their own (reproduce them, check them, and rewrite what they do not stand
    behind) and describe the AI's role accurately (`docs/AUTHOR_CHECKLIST.md` section 4,
    `paper/v2/sections/ai_use.tex`); IEEE and ACM ask for the statement in the acknowledgments.
12. **Re-run the novelty search** within a month of submission (`docs/NOVELTY.md`, last section)
    and `make verify-refs`.
13. **Have people check what an AI produced.** The code, proofs and text were produced by an AI
    system under your direction, and the internal reviews (`docs/REVIEW_V2.md`) and the
    remediation after the external audit (`docs/REMEDIATION.md`) were by AI systems too; they do
    not replace human verification (`docs/AUTHOR_CHECKLIST.md`). Before submission, a person with the
    background should check, line by line, Theorem 1 and Propositions 1-3 (`docs/PROOFS_V2.md`
    sections 2-6, paper appendix A) and the spread proposition of section 5.2 (`PROOFS_V2.md`
    section 9, corrected on 2026-11-04 after an outside review: a spread alarm reduces to a
    single p95 threshold only when the spread is monotone in the p95), and both authors should be
    able to rerun the main analyses themselves (the commands in
    `paper/v2/sections/E_reproducibility.tex` and the README).
14. **Fallback venues** if TMLR declines: *Performance Evaluation* (Elsevier), whose scope names
    measurement and monitoring, workload characterization and statistical analysis
    ([journal page](https://shop.elsevier.com/journals/performance-evaluation/0166-5316)); check its
    Guide for Authors for any fee on the non-open-access route. Also IEEE TNSM (non-open-access
    route, no fee up to 10 pages) or JSys (next deadline 1 March 2027); ACM TOMPECS only if ASU's
    ACM agreement covers its open-access charge. Submit to one venue at a time.

## D. Stronger evidence (raises the venue tier)

15. **Run the GPU study** only with authorization for the spend: freeze the draft pilot protocol
    (`docs/PROTOCOL_GPU_PILOT.md`, NOT REGISTERED, NOT EXECUTED: a pilot and a 12-run minimal
    viable study, about 7.5 GPU-hours, roughly $8-30 on one 24 GB-class GPU), measure capacity
    with `scripts/gpu_experiment/capacity.py`, then follow `docs/GPU_EXPERIMENT.md`. With about
    ten eligible episodes the minimal study is descriptive, not a test of the hypothesis.
