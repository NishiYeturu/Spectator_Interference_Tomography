# Progress

Read this first. Do not redo finished work.

## Where things are

- Code, tests (23 passing) and the frozen protocol are on branch `reckon/main` of the private
  repository `ayaan-kk/SIT-2` (a new repository could not be created from the cloud session).
- Local working copy in the cloud session: `/home/claude/reckon`; upstream code in
  `/home/claude/third_party/rtc`; policies in `/home/claude/assets/rtc/bc/31/policies`;
  Python environment `/home/claude/envs/kinetix`. If the cloud workspace was reset, rebuild from
  `environments/kinetix/PINS.md`.

## Done

- Executor with fake-environment tests; parity with upstream on `grasp_easy` (0.95 solved with no
  delay, 0.50 at delay 4 and horizon 4, 64 episodes each, both implementations).
- Prior-work check: `docs/NOVELTY.md`. Verdict: an evaluation study, not a new method.
- Protocol frozen: `docs/PROTOCOL.md`.

## In flight

- Development pilot (seeds 502, 1000): `/home/claude/logs/pilot1.log`.
- Test campaign: `tools/run_campaign.sh test 110`, repeated until six levels have a `DONE` file
  under `results/kinetix/test/`. Each call runs at most 110 minutes. After each call: commit
  `results/kinetix` (step logs are git-ignored) and push to `store reckon/main`.

## Next actions

1. Keep relaunching the campaign until six levels are done (about 17 hours of simulation).
2. `python experiments/kinetix/analyze.py --phase test --out results/kinetix/test_report`.
   Before reporting, restrict the Holm correction to the 12 primary contrasts in the protocol.
3. Figures (cost against solve rate per regime; nominal against empirical false-trigger rate),
   then the manuscript in `paper/track2_ieee/` with the IEEEtran class. Cite only entries in
   `docs/NOVELTY.md`; fields marked UNVERIFIED must be checked first.
4. Independent review of statistics and claims before calling the draft done.

## Owner actions at the end

- Submit the manuscript and post to arXiv (needs an endorsement).
- Decide whether to move this branch into its own repository.

## Not in this run

- Anything needing a graphics card: the model speed-up track and the second simulator.
- The unpushed work in the three recovery files of the original study.
