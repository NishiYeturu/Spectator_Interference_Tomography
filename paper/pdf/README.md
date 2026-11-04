# Built paper, v0.1.0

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
