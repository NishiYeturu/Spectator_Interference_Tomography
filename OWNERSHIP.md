# Ownership and authorship

## Who did what

- **Ayaan Khan (owner).**
  - Chose the research direction (inference timing for robot policies), the venue family (IEEE) and the constraints: simulation only, no spending, private code.
  - Decides whether and where to submit, and answers reviewers.
- **AI assistant (Claude, Anthropic).**
  - Searched the prior work.
  - Wrote the protocol, the code, the tests and the analysis.
  - Ran every simulation.
  - Drafted the manuscript and the figures.

All of this was done in a cloud session under the owner's instructions.

## What this means before you submit

1. **Disclose the AI use.** IEEE requires AI-generated content to be disclosed in the Acknowledgments, naming the system and the sections where it was used ([IEEE guidance as summarized by IEEE CAS](https://ieee-cas.org/publications/using-ai-generated-content-ieee-article)). The manuscript already has that paragraph. Do not delete it. AI systems cannot be authors under IEEE policy, so you are the sole author and you are responsible for every claim.
2. **Be able to defend every line.** Before submitting, work through `docs/OWNER_GUIDE.md`. If you cannot answer a question there without looking, read the referenced file until you can. Reviewers and interviewers will ask exactly these things.
3. **Never present the numbers as anything other than what they are.** They are simulation results on six 2-D Kinetix tasks with small released policies (plus, if it is added, a 3-D ALOHA benchmark in MuJoCo). The paper says so in its abstract, setting and limitations. Keep it that way in your resume, cover letters and interviews.
4. **Do not change a number by hand.** Every number comes from `experiments/kinetix/analyze.py` through `make_tex.py`. If you edit the text, edit the words, not the macros.

## How to describe this work honestly (resume / interviews)

> Designed and ran a pre-registered simulation study of when asynchronous action-chunking robot policies should re-query under inference delay. I compared calibrated refresh triggers with cost-matched fixed schedules and a random-trigger control across six dynamic tasks, and found no measurable gain from timing at these delays. I showed that offline-calibrated thresholds under-fire once deployed because the trigger shifts the states it sees, and derived the bias of an online calibrator that sees only request-time labels; simulation agrees in direction and order of magnitude, and weighted audits remove most of it. Built with substantial AI assistance (disclosed).

If asked how much was AI-built, say so plainly and explain the parts you can explain. The work has a frozen protocol, process-only gates and full provenance, which makes it easy to defend as long as you understand it.
