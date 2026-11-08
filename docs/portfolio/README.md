# Portfolio materials

For applications and interviews, kept apart from the research: nothing here appears in the
manuscript, and the manuscript names no employer. Every number in these files comes from a
committed result and says where.

| File | What it is |
|---|---|
| [RESUME.md](RESUME.md) | three résumé entries, each aimed at a kind of role, with the evidence behind every bullet |
| [PROJECT_SUMMARY.md](PROJECT_SUMMARY.md) | a one-page description of the project for a reader who has not seen it |
| [INTERVIEW_PREP.md](INTERVIEW_PREP.md) | ten walkthroughs with the questions an interviewer would ask and answers grounded in the repository |
| [VERIFICATION_PLAN.md](VERIFICATION_PLAN.md) | a seven-week plan to understand and personally verify each part of the implementation, with a pass-or-fail check per week |

**Rules for using them.**

- Say how the project was built: you originated the research question, set the requirements and
  directed the work; an AI coding agent wrote most of the code and drafts
  (`docs/CONTRIBUTION_RECORD.md`). The entries are written that way. Do not reword them into
  claims of having personally implemented a component unless you did, and can show it.
- Use a number only if you can open the file it comes from and explain how it was measured.
- The platform has synthetic traffic and injected faults, no users. Never describe it as a
  production service, and never describe a drill as an outage.
- The GPU study was not run; the cloud deployment was not made; GitHub Actions never ran. Say
  "designed", "validated" or "not run" exactly as the status table in the README does.
- Nothing here implies experience in any industry beyond what the repository shows.
- `docs/PORTFOLIO.md` and `docs/CAREER.md` are from an earlier phase and superseded: do not use them.
