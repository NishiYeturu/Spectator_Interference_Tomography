# Verification plan: understanding the implementation yourself

An AI coding agent wrote most of this repository under your direction. Before you present any
part of it as work you can stand behind in an interview, you should be able to explain it
without notes, change it, and predict what the tests and the platform will do. This plan gets you
there in seven weeks of evenings (about 6-8 hours a week). Each step ends with a check you can pass
or fail on your own; do not move on until you pass it.

Set up once: clone the repository, `make install`, `make test` (the fast suite must pass on your
machine), and read `README.md` and `docs/STATE.md`.

## Week 1: the streaming engine (what a window means)

- Read `docs/platform/SEMANTICS.md` sections 1-4, then `src/sit/ops/engine.py`: `ingest`, `_apply`,
  `advance`, `_close_stream`.
- Exercise: write a new test in `tests/test_ops_engine.py` in which a terminal event arrives after
  its window closed, and predict its status (`late`) before you run it. Then one for a duplicate
  delivered after its id was forgotten.
- Check: explain, on a whiteboard, why `dedup_retention` must be at least `request_timeout`, what
  the in-flight bounds really count (records held, not concurrency), and the request rate at which
  each bound refuses (`docs/operations/CAPACITY.md`).

## Week 2: durability (what survives a crash)

- Read `src/sit/ops/journal.py`, `state.py`, `backup.py` and `docs/operations/DISASTER_RECOVERY.md`.
- Exercise: run `tests/test_ops_storage.py::test_sigkill_during_writes_never_corrupts_the_journal`
  and `tests/test_ops_backup.py`; then break something on purpose (flip a byte in a checkpoint in a
  temporary directory) and watch recovery fall back to the previous checkpoint.
- Check: explain the order of checks before anything is unpickled, why the journal is written
  before an input is applied, what `ack: durable` promises and what `fsync: interval` gives up.

## Week 3: SLOs and alerting (why a page fires when it does)

- Read `docs/platform/ALERTS.md` (the burn-rate arithmetic), `deploy/config/slo.yaml`,
  `src/sit/ops/promgen.py` and `deploy/prometheus/tests/sit-rules.test.yaml`.
- Exercise: promtool scenario 1 sends 50% errors on the canary from minute 60 and asserts that
  no availability burn alert fires at 59 minutes and that four do at 75. Compute by hand the
  minute at which the fastest rule (1h and 5m windows, 14.4 times the budget; ALERTS.md) starts
  to hold, add an `eval_time` just before and just after it to the scenario, and check your
  answer (`bash scripts/ci/check-prometheus.sh`). Then do the same for a 10% error rate in a copy
  of the scenario.
  Change one SLO objective, regenerate the rules (`sit gen prometheus-rules`) and predict which
  scenarios break.
- Check: explain why a 95% latency SLO cannot page in under 43 minutes, and which alerts page
  versus ticket and why. Then explain why ConfigReloadFailed never fired in the first run of
  drill 12 (`docs/AUDIT_V3.md` I50: what `increase()` does with a series that first appears at
  1) and which test now guards against it.

## Week 4: the platform on Kubernetes (operate it)

- Bring up the local cluster (`scripts/local/kind-up.sh`), forward the ports, open the
  dashboards, and run one drill (`python3 scripts/drills/drill.py run crash-loop`).
- Exercise: read the drill's `timeline.json` and reconstruct the incident in your own words; then
  run the restore drill (`scripts/drills/restore_drill.py --mode fresh`) and compare its record
  with `docs/operations/DISASTER_RECOVERY.md`.
- Check: explain every rule in `deploy/k8s/base/monitor/rbac.yaml`, what the kill switch does
  and survives, and why the action controller verifies against available pods. Explain, from the
  ReplicaSet history, how a drill's bare `rollout undo` once put the canary on an older template
  (I51), and how the harness now avoids it.

## Week 5: performance (where the time goes)

- Read `docs/platform/BENCHMARKS.md` (both harnesses, and why the first one's HTTP figure was
  withdrawn) and `experiments/bench_ops_v3.py`.
- Exercise: run `python3 -m experiments.bench_ops_v3 --quick --allow-dirty --out /tmp/b` and one
  full part (`--only close`) on a quiet machine; compare your numbers with the committed ones and
  explain any difference.
- Check: explain what blocks the monitor's event loop, what `sit_event_loop_lag_seconds`
  measures, and why the gateway's own lag is an error in every TTFT it reports.

## Week 6: the research (what the paper does and does not claim)

- Read the manuscript (`paper/v3/`), `docs/PROTOCOL.md` and one production protocol
  (`docs/PROTOCOL_P4.md`); run `python scripts/verify_all.py` (or its quick variant) and open
  one regenerated table.
- Exercise: reproduce one headline number from its raw result file with your own few lines of
  code.
- Check: state the main result and its limits in two minutes, including the negative results,
  the power of each study, and what the closed-loop pilot E1 shows and does not show.

## Week 7: the claims you are most likely to be asked about

- Gateway timestamp error: rerun the gateway part of the third harness
  (`python3 -m experiments.bench_ops_v3 --only gateway --allow-dirty --out /tmp/g`), explain why the
  backend is a stand-in that sleeps, and why single repetitions at 64 concurrent requests reach
  tens of milliseconds while the medians stay near 1 ms.
- Every row of the safety-requirements table (`docs/platform/ACTIONS.md`): run its test, then
  break the property it names (for example, make `Trigger.matches` always true, or remove the
  `wait_for` bound) and watch the test fail.
- The serving knee: rerun `scripts/ops/inference_knee.py` on the local cluster with nothing else
  running and compare the first failing rate with `docs/operations/CAPACITY.md`.
- E1: from `results/experiments/e1/`, recompute the bad requests per arm and explain why no
  trigger acted.
- The calibration proof: re-derive the long-run false-alarm bound of the tracking rule
  (`docs/PROOFS_V2.md`) on paper, and run its exhaustive and property tests.

## Which check unlocks which résumé bullet

| Résumé bullet (`RESUME.md`) | Pass these first |
|---|---|
| A1 (monitor, alerting, durability) | weeks 1-3 |
| A2 (operation, drills) | week 4 |
| A3 (automatic mitigation) | week 4 and the safety-requirements item of week 7 |
| B1 (gateway) | the gateway item of week 7 |
| B2 (knee, E1) | the knee and E1 items of week 7 |
| B3 (manuscript) | week 6 and the proof item of week 7 |
| C1-C3 (performance) | week 5 |

Record each pass as a commit of your own (your exercise test or notes, without the AI
co-author trailer), dated, and ask another person to review it; list it in
`docs/CONTRIBUTION_RECORD.md`. Until then the bullet keeps its "directed" verb.

## Until you have passed a week's check

- Describe that part as directed by you and written by an AI coding agent, never as "built" or
  "implemented" by you.
- Do not quote its numbers in an interview: you will be asked how they were measured.
- Keep `docs/CONTRIBUTION_RECORD.md` accurate: when you rewrite or substantially change a part
  yourself, record it there, with the commit.
