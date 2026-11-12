# Owner guide: understand and defend Reckon

Work through this guide before you submit or talk about the project. Each section ends with
questions to answer **out loud, without looking**. If you get stuck, the file named in brackets
has the answer.

---

## 1. The problem in one paragraph

Large robot policies predict a *chunk* of future actions per call (here H = 8). A call takes time,
so on a real robot the old chunk keeps running while the next is computed. When the new chunk
arrives, it was computed from an observation that is now d steps old, so its first d actions are
already in the past and are dropped. Every call costs compute, so a policy can call on a
fixed schedule (every s steps) or only when its plan looks stale. **The question:** at the same
number of calls, does deciding *when* to call help? And if you set a threshold to get a target
false-alarm rate, does that rate hold once the trigger starts changing what the robot sees?

**Questions**
- What is an action chunk, and why does inference delay make execution asynchronous?
- Why are the first d actions of a new chunk dropped? [src/reckon/kinetix/executor.py, `arrive`]
- What is "cost" in this paper? (Requests per control step, forced and audit requests included.)

## 2. The simulator and the policies

- **Simulator:** Kinetix, a 2-D physics simulator in JAX, with six levels.
- **Policies:** the flow-matching policies released with the real-time chunking (RTC) paper. Five flow steps, chunk length 8. We do not train them.
- **New chunks:** generated with RTC's guided sampling, so a new chunk continues the one being executed. Our per-environment version matches upstream to 1e-4 [tests/test_guided_parity.py].
- **Parity:** our executor reproduces upstream's own evaluation (G2) [PROGRESS.md, docs/QUALITY_GATES.md].

**Questions**
- Why switch from unguided to guided chunks, and when was that decided? (Before any test-seed run; protocol deviation 1. Unguided resampling made frequent re-querying *worse*, which would have confounded the question.)
- What does "first episode per environment" mean, and why use it? (It matches how upstream reports results, and each environment then contributes one independent episode.)

## 3. The staleness label (simulation only)

At every step we also sample a fresh chunk at the current state. D is the RMS difference between
the executing chunk and the fresh one over the two actions after the delay. A step is *normal* if
D < ε, where ε is the 0.9 quantile of D when the policy is re-queried every step with no delay.
A *false trigger* is a trigger at an eligible normal step.

**Questions**
- Why is the label unavailable on a real robot? (It needs an extra policy call at every step.)
- Which calibrators may use it, and which may not? (Only `trackfull` and the oracle use it at every step. The deployable ones see it only when a request was made, which is when a real robot would see the new chunk.)

## 4. The arms

| Arm | What it does |
|---|---|
| Fixed s | Request every s steps |
| Random p | Request with probability p at each eligible step: the **control** that spends without timing |
| Label-based reference ("oracle" in the code) | Request exactly when the step is labelled stale (uses the label). **Not an upper bound**: the label is a proxy that also fires on sampling noise, and this arm's cost is not controlled |
| Split (drift / learned) | Fixed threshold from split conformal on one score per episode of a calibration run |
| Track full / IPW / naive | Online quantile tracking, fed by every label, by request labels plus weighted audits, or by request labels alone |
| Rate (drift / learned) | Label-free tracking that drives the trigger rate to a target |

The drift score is the RMS distance between the current observation and the one the executing chunk
was computed from. The learned score is a logistic regression of "stale" on per-dimension drift and
chunk age, fit on separate rollouts.

**Questions**
- Why is the random trigger the most important baseline? (Without it, a gain could come from *spending differently* rather than from *timing*.)
- How is each arm matched to a fixed schedule? (Per level, the cheapest fixed schedule that costs at least as much. That is conservative for the trigger: the baseline spends up to about 1.2× more. `experiments/kinetix/sensitivity_interp.py` also compares each arm with the fixed curve interpolated at exactly its cost; the conclusions do not change.)
- Is the random trigger rate-matched? (No. Its probability is fixed, and the paper reports the setting closest in cost, p = 0.1, and says so.)

## 5. Statistics

- **Episodes:** 128 per arm per level and regime, on held-out seeds, paired across arms by environment index (same initial states).
- **Effect size:** paired difference in solve rate against the matched fixed schedule, with a paired-bootstrap 95% CI.
- **Test:** exact McNemar, the right test for paired binary outcomes.
- **Multiplicity:** Holm correction over the **eight pre-registered primary contrasts**: {drift, learned} × {split, rate} × {constant, bursty}. Every other p-value is descriptive.
- **Rates:** episode bootstrap for ratio rates such as false triggers per eligible normal step. Episodes are the independent unit, not steps.

**Questions**
- Why McNemar and not a two-proportion z-test? (The samples are paired.)
- Why bootstrap over episodes and not over steps? (Steps within an episode are correlated.)
- What is the gate G5, and why is it not a p-hacking rule? (It is about precision only: it adds a block if an interval is too *wide*, whatever the direction, for every arm, never selectively.)

## 6. Proposition 1 (the theory contribution)

The naive calibrator updates τ only at labelled steps. Every alarm triggers a request, so every
alarm is labelled. A non-alarm step is labelled only with probability q (audits and forced
refreshes). At equilibrium the expected update is zero:

    r(1 − α) = α q (1 − r)  ⇒  r = α q / (1 − α + α q) < α  when q < 1.

So it **under-triggers**: too few false alarms, and too few refreshes. With inverse-probability
weights (each audited non-alarm weighted 1/a), the expected update is r(1 − α) − (1 − r)α, which
is zero at r = α, so the bias disappears. We measure q directly and compare the prediction with the
measured rate [experiments/kinetix/naive_q.py].

**Questions**
- Derive the formula on a whiteboard.
- Why do forced refreshes make the bias smaller? (They raise q.)
- The measured rate is about three times the predicted fixed point. What does that mean? (The direction and order of magnitude agree, which supports the mechanism, but the formula is only an expected-update condition at a stationary threshold. Candidate causes of the gap: a short run that starts from the split threshold, noise from a constant step summed over 128 environments, and labels arriving d steps late. The first was tested with `experiments/kinetix/naive_dynamics.py` (exploratory, `results/kinetix/test_report/naive_dynamics.json`): it reruns the naive arm, checks the final threshold matches the saved run, and splits each run into quarters. The threshold starts at the split value, which fires far more often, and rises during the first quarter on every level. Pooled, the rate falls from 6.1% in the first quarter to 1.2% in the last, where the prediction from that quarter's q is 1.2% (bursty: 5.8% to 1.4%, predicted 1.3%). So most of the gap is a start-up transient. Caveats you must say: it is not uniform (on the two levels with the shortest episodes the threshold is still rising at the end; on long levels it overshoots and the late rate is near 0), and later quarters pool fewer, longer episodes, so the composition changes.)
- If a reviewer asks for a longer run: the right experiment is to warm-start the naive calibrator and run it for many more steps; that is a natural follow-up, not in this paper.

## 6b. Why split-conformal thresholds under-fire once deployed (exploratory)

Split conformal gives a threshold whose exceedance rate is α *on the calibration distribution*:
one score per episode from a run under the longest fixed schedule. Once the trigger is live, it
refreshes earlier than that schedule, so the chunk being executed at a normal step is *younger*
on average. Drift and the learned score both grow with chunk age, so younger chunks exceed τ less
often, and the deployed false-trigger rate falls below α. This is a feedback-induced covariate
shift: the act of triggering changes the distribution the threshold was calibrated on.

`experiments/kinetix/split_shift.py` measures three numbers per level:
the exceedance on every calibration step, the same exceedance reweighted by chunk age to the
deployed age mix, and the deployed rate. If age reweighting closes most of the gap, age is the
mechanism. It is labelled exploratory in the paper because it was not in the frozen protocol.

**Questions**
- Why is a split-conformal guarantee not violated here, even though the deployed rate is not α? (The guarantee is for exchangeable data. Deployment breaks exchangeability, because the trigger changes which states occur.)
- Why do online calibrators not have this problem in the same way? (They update τ on the deployed distribution itself.)
- What would you check on hardware to see if the same shift happens? (Log chunk age and score at every step, with and without the trigger.)
- Which published method is this related to? (Weighted conformal prediction under covariate shift, Tibshirani et al. 2019: reweighting by the likelihood ratio of a covariate, here chunk age.)

## 6c. Does staleness matter for success? (exploratory)

`experiments/kinetix/label_relevance.py` asks whether arms with fewer stale steps solve more often
*at equal cost*. Stale fraction and cost are almost collinear, so it reports the partial rank
correlation given cost, per level, with average ranks for ties. The association is weak: negative
in every level under bursty delay, less consistent under constant delay. This fits the
label-based reference gaining nothing.

**Questions**
- Why a partial correlation and not a plain one? (A plain correlation mostly measures cost.)
- Why does a weak association make the null results less surprising? (If the label barely predicts success at equal cost, timing requests by the label cannot buy much.)

## 7. What the results say

Read `paper/track2_ieee/main.pdf`, section Results, and the tables `tab_primary.tex` and
`tab_calibration.tex`. Be ready to state:
- the pooled difference of each primary contrast, with its CI and adjusted p-value (none is significant after Holm; the intervals allow gains of up to about 6 points);
- whether triggers beat the random control at a similar cost;
- what the label-based reference shows (it also gains nothing measurable, so knowing the label perfectly buys little at these delays);
- how far split-conformal thresholds drift from their nominal rate once deployed, and in which direction (they fire less often than nominal; chunk age explains most of it);
- how close the weighted-audit tracker gets to nominal, and why the naive one falls far below it.

**Secondary study at a 2-step delay (`d2`).** Same arms, run after the primary campaign. Its test plan (the same four contrasts, Holm-corrected within `d2` only) was written into `docs/PROTOCOL.md` before any `d2` result was analyzed. It repeats both findings: no contrast is significant (estimates between about -1 and +1 point, upper limits at most about +5), split thresholds again under-fire (about 14-16% at a nominal 20%), and the naive calibrator again falls to about 5%. It is reported separately, never pooled with the primary family. `d2` also has its own bootstrap random stream in `analyze.py`, so adding it left every primary number exactly unchanged (check: `git diff` of `pooled.csv` rows for `d1` and `burst`).

The main results are **null**. That is a finding, not a failure: "no difference was shown, and here is how large a gain the data still allow" is the honest sentence. Never say "the triggers are equivalent to fixed schedules"; the study was not designed as an equivalence test.

Never round in your favour. If a CI includes zero, say "no detectable difference at this sample size".

## 8. Reviewer objections and honest answers

| Objection | Answer |
|---|---|
| "Simulation only, 2-D tasks." | True and stated. The question is about execution timing and calibration under feedback, which the simulator isolates cleanly: delay, label, budget. Hardware is future work. |
| "The label needs an extra call per step." | Yes. It defines the ground truth only. Deployable calibrators see it only at requests, and the rate-tracking triggers use no label. |
| "Drift is a weak score." | Deliberately simple. The learned score is the stronger variant, and even a trigger that fires on the label itself gains nothing measurable. |
| "Your baseline gets more budget." | Yes, by the frozen matching rule, which favours the baseline. The interpolated equal-cost sensitivity analysis gives the same conclusions. |
| "A null result is not publishable." | It answers a practical question with a pre-registered design and tight intervals, and the calibration findings (feedback-induced shift, Proposition 1, weighted audits) are positive results. |
| "Why not compare with PACE / AutoHorizon?" | Those choose horizons from model internals and are mostly evaluated synchronously. Our question is budget-matched timing under delay. They are cited, not reimplemented, because their code and models differ. |
| "Holm over 8 contrasts is arbitrary." | It was frozen before any test-seed run (docs/PROTOCOL.md, tag `t2-protocol-frozen`). |
| "Small effects." | Effects are reported with intervals whatever their size. G5 fixes precision, not significance. |

## 9. Code map

- `src/reckon/kinetix/executor.py`: asynchronous execution, triggers, calibrators, logs (JAX `lax.scan`).
- `src/reckon/kinetix/sim.py`: Kinetix environment and policy loading, guided sampling, episode summaries.
- `src/reckon/calibration.py`, `src/reckon/stats.py`: conformal threshold and statistics.
- `experiments/kinetix/campaign.py`: every run in the protocol (resumable).
- `experiments/kinetix/analyze.py`, `figures.py`, `make_tex.py`, `naive_q.py`, `split_shift.py`, `label_relevance.py`, `sensitivity_interp.py`: from saved runs to the PDF.
- `src/reckon/executor_np.py`, `src/reckon/aloha/sim.py`, `experiments/aloha/campaign.py`, `docs/PROTOCOL_3D.md`: the 3-D ALOHA study (PyTorch, run on a GPU).
- `docs/PROTOCOL.md`, `docs/QUALITY_GATES.md`, `docs/NOVELTY.md`, `docs/VENUE_RULES.md`.
- `experiments/kinetix/naive_dynamics.py`: exploratory; Proposition 1 gap by quarter of the run.

## 10. Reproduce one number yourself

```bash
# environment: environments/kinetix/PINS.md
python experiments/kinetix/analyze.py --phase test --out /tmp/report
grep '^d1,split,a0.2' /tmp/report/pooled.csv
```
The tables' SHA-256 hashes are in `results/kinetix/test_report/provenance.json`. Yours should
match.
