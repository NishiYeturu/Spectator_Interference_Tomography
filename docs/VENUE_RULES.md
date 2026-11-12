# Venue rules (checked 2026-11-11)

Rules read from the official pages on 2026-11-11. Re-check them before you submit, because they change.

## Primary target: IEEE Robotics and Automation Letters (RA-L)

| Rule | What it says | Source |
|---|---|---|
| Length | 6 pages in two-column IEEE format, **including figures and references**. Up to 2 more pages at US$175 each, 8 pages maximum, also during revision. | [RA-L Information for Authors](https://ieee-ras.org/publications/ra-l/information-for-authors-ra-l), [RA-L FAQ](https://ieee-ras.org/publications/ra-l/faq) |
| Review | Double-anonymous, at least two reviewers. | [Information for Authors](https://ieee-ras.org/publications/ra-l/information-for-authors-ra-l) |
| Anonymization | No names or affiliations anywhere, including PDF metadata. No links that reveal identity (GitHub); use an anonymous mirror such as anonymous.4open.science. Self-citations in the third person. Acknowledgments only after acceptance. | [Rules for the double-anonymous review process](https://www.ieee-ras.org/publications/rules-for-the-double-anonymous-review-process/) |
| arXiv | Allowed. The arXiv version must match the submitted version. | [Double-anonymous rules](https://www.ieee-ras.org/publications/rules-for-the-double-anonymous-review-process/), [RA-L FAQ](https://ieee-ras.org/publications/ra-l/faq) |
| Multimedia | One video, inside a single zip of at most 50 MB, with ReadMe.txt and Summary.txt. No supplementary text or figures. | [Information for Authors](https://ieee-ras.org/publications/ra-l/information-for-authors-ra-l) |
| Submission system | PaperPlaza: ras.papercept.net/journals/ral | [Information for Authors](https://ieee-ras.org/publications/ra-l/information-for-authors-ra-l) |
| Open access | Optional; chosen after acceptance. APC is US$2800 for 2026 submissions. Students get no discount. Without open access there is no APC; overlength pages are the only charge. | [Information for Authors](https://ieee-ras.org/publications/ra-l/information-for-authors-ra-l) |
| Conference option | No conference-specific submission deadlines. An *accepted* paper can be transferred to one conference within 270 days of acceptance, if its acceptance falls in that conference's window: ICRA 2027 until 2026-12-31; IROS 2027 and CASE 2027 until 2027-04-30; Humanoids 2027 until 2027-06-30 (checked 2026-11-11). It cannot be under review at RA-L and a conference at the same time. | [RA-L page](https://www.ieee-ras.org/publications/ra-l), [RA-L FAQ](https://ieee-ras.org/publications/ra-l/faq) |
| AI use | IEEE requires AI-generated content to be disclosed in the Acknowledgments. The disclosure names the system and the sections where it was used. Copy-editing use is exempt. | [IEEE CAS: Using AI-generated content in an IEEE article](https://ieee-cas.org/publications/using-ai-generated-content-ieee-article) |

### How the manuscript meets these rules

- `paper/track2_ieee/main.tex` builds in two modes.
  - `\reviewtrue` (the default): anonymous. No author block. The repository link points to an anonymous mirror placeholder. The AI disclosure stays in an anonymous form because IEEE requires it.
  - `\reviewfalse`: camera-ready, with author block and acknowledgments.
- The review PDF is checked for author strings and metadata (`tools/check_anonymous.sh`).
- The 6-page target includes references. Anything over 6 pages costs $175 per page, so the build fails the page gate (G8) above 6.

## Backup 1: IEEE Transactions on Robot Learning (T-RL)

- Up to 12 pages in Transactions format, including references and biographies. Double-anonymous review. APC US$2800 if you choose open access. Source: [T-RL Information for Authors](https://www.ieee-ras.org/publications/t-rl/information-for-authors/).
- **Risk:** T-RL says "Applications in real hardware in addition or to complement evaluation in simulation are expected." A simulation-only paper is weak there unless hardware results are added (for example, the SO-101 later).

## Backup 2: IEEE Transactions on Automation Science and Engineering (T-ASE)

Re-check its rules before switching. It favors automation and systems framing, and longer papers are allowed.
