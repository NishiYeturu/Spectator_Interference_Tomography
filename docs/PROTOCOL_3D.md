# Protocol amendment: 3-D ALOHA study

**Status: DRAFT.** Frozen (git tag `t3d-protocol-frozen`) after the development pilot and before any
test-seed run. Until then the numbers marked *(pilot)* may change; nothing else will.

## Question

Do the findings of the Kinetix study hold on 3-D, contact-rich, image-based manipulation with a
different policy class? Same question, same arms, same calibration, same statistics.

## Setting

- Simulator: MuJoCo bimanual ALOHA (`gym-aloha 0.1.5`), tasks `transfer_cube` and `insertion`,
  50 Hz, 400 steps per episode, success = reward 4. Each environment runs one episode.
- Policies: the released ACT checkpoints `lerobot/act_aloha_sim_transfer_cube_human` (revision
  `ba73b27`) and `lerobot/act_aloha_sim_insertion_human` (revision `33259aa`), SHA-256 pinned in
  `tools/laptop_setup.sh`. Chunk length H = 100, deterministic at inference. We do not train them.
- New chunks are computed from the current observation only (ACT has no inpainting). This differs
  from the Kinetix study, where new chunks continue the executing one.
- Executor: `src/reckon/executor_np.py`, checked against the JAX executor on 8 arms
  (`tests/test_executor_np_parity.py`).
- Score features: the top image in grayscale, 20x20 block means (768 values in [0, 1]), then the
  14 joint positions standardized with the policy's statistics. Drift is their RMS change since
  the executing chunk's observation. The learned score is the Kinetix logistic regression on the
  same features plus chunk age, fit on 32 rollouts of a separate seed.
- Label: as in Kinetix (RMS over the 2 actions after the delay; eps = 0.9 quantile at sync).

## Arms

- Fixed schedules s in {1, 2, 3, 5, 8, 13, 20, 33, 50, 99} (a grid, since H = 100).
- Random control p in {0.02, 0.05, 0.1, 0.25, 0.5}; oracle.
- Split conformal (drift, learned) at alpha in {0.1, 0.2, 0.4}; calibration under the longest
  schedule (s = H - d) on its own seed.
- Tracking at alpha = 0.2: full, IPW (audit 0.05), naive.
- Rate tracking (drift) at {0.05, 0.1, 0.2, 0.4}; learned rate at 0.2.
- Delay regimes `d1` and `burst`, as in Kinetix.

## Endpoints and statistics

- Primary (3-D family, separate from the Kinetix family): pooled over the two tasks, paired
  difference in solve rate against the matched fixed schedule for `split_a0.2`, `lsplit_a0.2`,
  `rate_p0.2`, `lrate_p0.2` in `d1` and `burst`. Exact McNemar, Holm over these 8, paired bootstrap.
- Calibration: false-trigger rates of every calibrator; Proposition 1 check for `tracknaive`.
- Episodes per arm per task: *(pilot)* set from the measured run time so that the whole test
  campaign fits the available machine time; at least 128.
- Seeds: development 500-504 and 1000; test 2000 and 3000-3004, never used before freezing.

## Gates

G5 (precision), G7 (byte-identical rerun of one arm on the same machine) and G9 (independent
review) apply as in Kinetix. Results computed on a GPU are not expected to match a CPU bit for bit;
reproducibility is claimed per machine, and the machine is recorded with every run.
