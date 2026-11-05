# Built papers

## v0.2

Built from `v2/audit` after Campaign B's registered analysis, with `make -C paper v2 v2-preprint`
(every number from `paper/generated/numbers_v2.tex`); checksums in `SHA256SUMS`.

| File | What it is |
|---|---|
| `sit-v2-preprint.pdf` | Named preprint (Ayaan Khan, Arizona State University; Sreenishanth Yeturu, The Grainger College of Engineering, University of Illinois Urbana-Champaign), 32 pages; main text 15 pages, then references and appendices A-E. Share this one. |
| `sit-v2-tmlr.pdf` | Anonymous TMLR submission build of the same text: no names, emails or repository link (checked). Its "Under review" header comes from the template's anonymous mode; the paper has not been submitted. |

## v0.1.0

Built from `main` at the merge of #9 (the commit to tag `v0.1.0`) with
`make -C paper tmlr preprint workshop arxiv`;
checksums in `SHA256SUMS`. Rebuild them yourself with the same command; every number in them comes
from `paper/generated/numbers.tex`.

| File | What it is |
|---|---|
| `sit-tmlr.pdf` | Anonymous TMLR submission build (main text 12 pages, appendices after the references). Its "Under review as submission to TMLR" header comes from the TMLR template's anonymous mode; it does not mean the paper has been submitted. Share the preprint instead. |
| `sit-preprint.pdf` | Named preprint for arXiv (authors and acknowledgments) |
| `sit-workshop.pdf` | 4-page non-archival workshop version |
| `sit-arxiv.tar.gz` | Flattened arXiv source bundle; compiles on its own |
