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

## Added for v0.2

| Item | Caveat |
|---|---|
| `liu2026copilot` (arXiv:2608.00101) | Title, authors and date read from the arXiv abstract page; the dataset's license is the Azure Public Dataset repository's (CC BY), not stated on the arXiv page. |
| `nixon2026year` (arXiv:2608.13573) | The trace is public (Hugging Face `harvardMadsys/chutes_metadata`, CC BY 4.0) and used in `PROTOCOL_P4.md`. Title and authors were read from the dataset card's citation block; check them against the arXiv page, which this environment could not open. |
| Coding-agent timing semantics | Inferred from ordering checks on one development day (timestamp marks the call's end); the publisher documents `duration_ms` as end-to-end but not the timestamp. Ask the publishers if possible. |
| Proofs (`docs/PROOFS_V2.md` sections 2-6, 9) | Checked by AI review and property-based tests only; a person should verify each derivation, and judge whether the selective-feedback range lemma is folklore. |
| Post-hoc dependence analysis | Whether a post-hoc cluster-robust bound may qualify a registered conclusion, and the wording, is a judgement for the authors (and reviewers). |
| GenTD26 terms | The repository permits use "for research or study purpose" but has no license file; confirm that publishing derived tables is acceptable. |
