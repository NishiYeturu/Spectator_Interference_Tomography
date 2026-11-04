# References to double-check before submission

Everything in `paper/references.bib` was verified live. These items carry a caveat from the
verification pass and should be checked by eye before the paper is submitted.

| Item | Caveat |
|---|---|
| `sockshop` | The repository URL was verified; the author field ("Weaveworks") is inferred from its README links. Use a neutral author if unsure. |
| Unveil (arXiv only) | The DOI listed on arXiv did not resolve on Crossref (2026-11-03); only the arXiv version is cited. |
| `qin2025mooncake` | Published FAST'25 title differs from the arXiv preprint title (documented in the entry). |
| Feldman et al. (TMLR) | Year inferred from the journal page. |
| Holm 1979, Basseville & Nikiforov 1993, Hyndman fpp3, LightGBM, Vovk 2003 | No DOI exists; confirmed from official pages. |
| `rahman2019taillatency`, `jung2026bystander`, `fu2026evttail`, `bhukar2024alertsuppression` | Verified to exist, but only title, authors and venue were read; skim the abstracts before citing them as "no guarantee" baselines. |
| Semantic Scholar / OpenAlex | Rate-limited during the novelty search; re-run the novelty queries in `docs/NOVELTY.md` within a month of submission. |
