# Legacy: Spectator Interference Tomography (simulation-only)

This is the pre-v0.1 SIT codebase, moved here unchanged (git history preserved) when the project
was rescoped to a single contribution: calibrated early warning of tail-latency SLO breaches.

What it contains: a simulator of co-located workloads with seven synthetic interference channels,
the IRBS randomized measurement protocol, an interference "tomography" matrix with bootstrap
intervals, and greedy/DPP/UCB placement schedulers. `results/` holds tables and figures from that
simulator.

**How to read these results.** They are produced by the same generative model that the method
assumes, so they show internal consistency, not real-world performance. They are not used in the
v0.1 paper, README, or career notes. See `docs/V1_AUDIT.md` for the audit.

To run it (unsupported):

```bash
cd experimental/tomography
python -m pip install -r requirements.txt
python -m sit.experiments.run_all --config sit/experiments/configs/quick.yaml
```
