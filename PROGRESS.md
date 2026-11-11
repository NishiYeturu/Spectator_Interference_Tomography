# Progress

Read this first, and don't redo finished work.

## Where things are

- **Repository.** Code, tests (26 passing), the frozen protocol and results live on branch `reckon/main` of the private repository `ayaan-kk/SIT-2`. A separate repository couldn't be created from the cloud session.
- **Cloud session paths.**
  - Working copy: `/home/claude/reckon`
  - Upstream code: `/home/claude/third_party/rtc`
  - Policies: `/home/claude/assets/rtc/bc/31/policies`
  - Python environment: `/home/claude/envs/kinetix`
- **If the workspace was reset,** rebuild from `environments/kinetix/PINS.md`.

## Done

- **Executor and parity.** The executor has fake-environment tests and matches upstream (G2).
- **Prior work.** Checked in `docs/NOVELTY.md`: this is an evaluation study, not a new method.
- **Protocol.** Frozen in `docs/PROTOCOL.md` (tag `t2-protocol-frozen`). Deviations were dated before the first test-seed run.
- **Venue rules.** Checked on 2026-11-11 and recorded in `docs/VENUE_RULES.md`. RA-L is double-anonymous, 6 pages including references, and requires an AI disclosure in the Acknowledgments.
- **Test campaign.** Five of six levels complete (`grasp_easy`, `catapult`, `cartpole_thrust`, `hard_lunar_lander`, `mjc_half_cheetah`; 60 result files each, checked). `mjc_swimmer` is running.
- **G10.** Venues of the seven formerly unverified citations were checked (docs/NOVELTY.md).
- **Pipeline from results to paper.** All of it is written and tested on partial data:
  - `analyze.py` writes the tables.
  - `figures.py` draws the three figures.
  - `naive_q.py` checks Proposition 1 and reruns the naive arm, which is also the G7 byte-identical rerun check.
  - `make_tex.py` writes `numbers.tex`, `tab_primary.tex`, `tab_calibration.tex` and copies the figures.

## In flight

- **Test campaign.** Run `tools/run_campaign.sh test 112` repeatedly until all six levels have a `DONE` file under `results/kinetix/test/`.
  - Each call runs at most 112 minutes and needs these environment variables: `RECKON_RTC_DIR`, `RECKON_RTC_POLICIES`, `PYTHON`.
  - After each call, commit `results/kinetix` and push to `store reckon/main`. Step logs are git-ignored.
  - Incident, 2026-11-11 about 16:13 UTC: a 3-D smoke test run in the same container ran out of memory, and the kernel stopped the `hard_lunar_lander` process mid-level. Every saved run file and log line was checked and is intact; the runner moved on to `mjc_half_cheetah` and `hard_lunar_lander` resumes from its saved runs in the next block (runs are seeded and independent, so resuming changes no number). Memory-heavy jobs no longer run next to the campaign.
- **3-D ALOHA study (secondary benchmark).** Code: `src/reckon/executor_np.py`, `src/reckon/aloha/sim.py`, `experiments/aloha/campaign.py`; plan: `docs/PROTOCOL_3D.md` (draft). Runs on the owner's laptop GPU (WSL2), set up with `tools/laptop_setup.sh`. The full pipeline passed a smoke test with 6-step episodes in the cloud.

## Next actions

1. Finish the six primary levels. Then run the secondary d2 study: `--regimes d2` through `campaign.py`, one level at a time.
2. Generate the report and figures:
   - `python experiments/kinetix/naive_q.py --phase test --out results/kinetix/test_report/naive_prediction.json`
   - `python experiments/kinetix/split_shift.py --phase test --out results/kinetix/test_report/split_shift.json` (exploratory: why split thresholds under-fire; also a second G7 rerun check)
   - `python experiments/kinetix/label_relevance.py --phase test --out results/kinetix/test_report/label_relevance.json` (exploratory: does a lower stale fraction at equal cost go with a higher solve rate?)
   - `python experiments/kinetix/analyze.py --phase test --out results/kinetix/test_report`
   - `python experiments/kinetix/figures.py --report results/kinetix/test_report`
   - `python experiments/kinetix/make_tex.py --report results/kinetix/test_report --paper paper/track2_ieee`
3. Gate G5: check that every primary contrast's pooled half-width is at most 4 points. If not, run one more block on seed 2001 for the fixed schedules and the four primary arms.
4. Write the results prose, using only `\Num{...}` macros. Build the review PDF, which must be 6 pages or fewer and anonymous.
5. Gate G9: independent review. Fix what it finds.
6. Write the owner documents (`OWNERSHIP.md`, `docs/OWNER_GUIDE.md`, `PORTFOLIO_SUMMARY.md`) and the submission package.

## Owner actions at the end

- **Anonymous mirror.** Create one on anonymous.4open.science; it needs a GitHub login. Put its URL in `main.tex` before submitting.
- **Submission.** Submit to RA-L through PaperPlaza. Posting to arXiv is optional and needs an endorsement; the arXiv version must match the submitted one.
- **Repository.** Decide whether to move this branch into its own repository.

## Not in this run

- Anything that needs a graphics card: the model speed-up track and the second simulator.
- The unpushed work in the three recovery files of the original study.
