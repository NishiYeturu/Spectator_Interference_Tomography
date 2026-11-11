# Prior work and what is left to claim

Checked 2026-11-11 by a separate literature pass that read the arXiv pages listed below (text
search of the HTML, not every figure or supplement). Venue fields it could not confirm on a
fetched page are marked UNVERIFIED and must be checked before citing.

## Verdict

**PARTIAL on every count. The paper is an evaluation study, not a new method.**

| Planned contribution | Verdict | What already exists | What was not found |
|---|---|---|---|
| C1: does a conformal trigger keep its false-trigger rate once the trigger changes the states visited? | PARTIAL | Conformal triggers for chunked policies (CheckVLA, episode level; Rewind-IL, step level on old-versus-new chunk disagreement). CheckVLA states that its guarantee does not cover repeated interventions. Online quantile tracking without exchangeability exists outside chunking (ACI, IQT, OCSP). | A step-level measurement of nominal versus empirical false-trigger rate for re-query triggers under asynchronous delay, against an online tracker. |
| C1b: labels are seen only when a re-query happens | PARTIAL; the mechanism is covered | Random exploration queries with known probability and inverse-propensity online updates under selectively observed outcomes: OCSP and IQT, also intermittent-feedback and semi-bandit online conformal prediction. | The application to chunk re-query with a self-agreement label, and a demonstration of what the naive calibrator does there. |
| C2: refresh rules at matched inference budget under delay | PARTIAL | Budget-matched adaptive-versus-periodic comparisons (CheckVLA, VLA-Corrector), mean-horizon matching (PACE), random and oracle horizon controls without rate matching (AutoHorizon), delay and horizon sweeps on Kinetix (RTC, the asynchronous-methods study). | One study on the released Kinetix policies that combines matched budget, a delay sweep, a rate-matched random trigger and an oracle trigger. |

Consequences for the manuscript:

- No "first", "novel" or "we propose" for the calibrators. The online rule is adaptive conformal
  inference; the audit-and-reweight rule is the one in OCSP and IQT. They are cited as such.
- The claim is empirical: what happens to these calibrators' nominal rates, and to success at
  matched budget, when they drive chunk re-queries under delay.
- The observation-drift score is deliberately simple. CheckVLA reports that an observation-only
  control is weaker than its world-model signal; a weak score here is a limitation to state.

## Objections a reviewer will raise

1. OCSP and IQT already publish audit queries with inverse-propensity online conformal updates
   and guarantees; C1b is an application.
2. CheckVLA already has a conformal trigger, latency-aware replacement and an invocation-matched
   periodic baseline, and already says the guarantee stops at the first intervention. This study
   quantifies a known caveat, in a 2D simulator, with a weaker score.
3. Matched-call, random and oracle controls exist (VLA-Corrector, AutoHorizon, PACE), and
   per-step correction methods hold up on Kinetix at long delays (A2C2, the asynchronous-methods
   study), which questions whether re-query timing matters there.

## Bibliography seen (arXiv ID; venue as stated on the fetched page)

| Key | Title | First authors | Year | Venue | arXiv |
|---|---|---|---|---|---|
| CheckVLA | CheckVLA: Execution-Time Verification with Action-Conditioned World Model for Long-Horizon Mobile Manipulation | Liu, Sun, Chao, et al. | 2026 | arXiv preprint | 2607.26789 |
| TempoWAM | Rethink Before You Execute: Adaptive Execution for World Action Models | Ye, Zhao, Yu, et al. | 2026 | arXiv preprint | 2608.09492 |
| Rewind-IL | Rewind-IL: Online Failure Detection and State Respawning for Imitation Learning | Zheng, Seenivasan, Johnson-Roberson, et al. | 2026 | IEEE RA-L (early access, per arXiv journal reference) | 2604.16683 |
| FIPER | Failure Prediction at Runtime for Generative Robot Policies | Römer, Kobras, Worbis, et al. | 2025 | NeurIPS 2025 | 2510.09459 |
| PACE | PACE: Phase-Aware Chunk Execution for Robot Policies with Action Chunking | Nie, Li, Liu, et al. | 2026 | NeurIPS 2026 | 2606.00537 |
| AutoHorizon | VLA Knows Its Limits: Adaptive Execution Horizons for Robot Policies | Wang, Zhang, Yan, et al. | 2026 | ECCV 2026 | 2602.21445 |
| VLA-Corrector | VLA-Corrector: Lightweight Detect-and-Correct Inference for Adaptive Action Horizon | Pan, Pan, Lu, et al. | 2026 | arXiv preprint | 2607.01804 |
| RTC | Real-Time Execution of Action Chunking Flow Policies | Black, Galliker, Levine | 2025 | NeurIPS 2025 | 2506.07339 |
| AsyncStudy | Understanding Asynchronous Inference Methods for Vision-Language-Action Models | Agouzoul | 2026 | arXiv preprint | 2605.08168 |
| ChunkSched | Action Chunk Scheduling for Batched Robot Policy Serving | Bansal, He, Arachchige, et al. | 2026 | arXiv preprint | 2608.00337 |
| BID | Bidirectional Decoding: Improving Action Chunking via Guided Test-Time Sampling | Liu, Hamid, Xie, et al. | 2024 | UNVERIFIED | 2408.17355 |
| OCSP | Risk-Aware Online Conformal State Probing | Talli, Popovski, Simeone | 2026 | arXiv preprint | 2609.25889 |
| IQT | Conformalized Interactive Imitation Learning: Handling Expert Shift and Intermittent Feedback | Zhao, Simmons, Admoni, et al. | 2024 | UNVERIFIED (listed as ICLR 2025) | 2410.08852 |
| IM-OCP | Mirror Online Conformal Prediction with Intermittent Feedback | Wang, Zecchin, Simeone | 2025 | arXiv preprint | 2503.10345 |
| SemiBandit | Stochastic Online Conformal Prediction with Semi-Bandit Feedback | Ge, Bastani, Bastani | 2024 | UNVERIFIED | 2405.13268 |
| FAIL-Detect | Can We Detect Failures Without Failure Data? Uncertainty-Aware Runtime Failure Detection for Imitation Learning Policies | Xu, Nguyen, Dixon, et al. | 2025 | RSS 2025 | 2503.08558 |
| Sentinel | Unpacking Failure Modes of Generative Policies: Runtime Monitoring of Consistency and Progress | Agia, Sinha, Yang, et al. | 2024 | CoRL 2024 | 2410.04640 |
| AAC | Adaptive Action Chunking at Inference-time for Vision-Language-Action Models | Liang, Wang, Wang, et al. | 2026 | CVPR 2026 | 2604.04161 |
| DVAC | Denoising Tells When to Replan: Denoising-Variance Adaptive Chunking for Flow-Based Robot Policies | Feng, Cheng, Shi, et al. | 2026 | arXiv preprint | 2606.03847 |
| A2C2 | Leave No Observation Behind: Real-time Correction for VLA Action Chunks | Sendai, Alvarez, Matsushima, et al. | 2025 | arXiv preprint | 2509.23224 |
| FeedbackCS | Conformal Prediction Under Feedback Covariate Shift for Biomolecular Design | Fannjiang, Bates, Angelopoulos, et al. | 2022 | PNAS 119(43) | 2202.03613 |
| ACI | Adaptive Conformal Inference Under Distribution Shift | Gibbs, Candès | 2021 | UNVERIFIED | 2106.00170 |
| Lei | Distribution-Free Predictive Inference For Regression | Lei, G'Sell, Rinaldo, et al. | 2016 (arXiv) | UNVERIFIED | 1604.04173 |
| ACT | Learning Fine-Grained Bimanual Manipulation with Low-Cost Hardware | Zhao, Kumar, Levine, et al. | 2023 | UNVERIFIED | 2304.13705 |
| DiffusionPolicy | Diffusion Policy: Visuomotor Policy Learning via Action Diffusion | Chi, Xu, Feng, et al. | 2023 | arXiv (extends an RSS 2023 paper) | 2303.04137 |
| Kinetix | Kinetix: Investigating the Training of General Agents through Open-Ended Physics-Based Control Tasks | Matthews, Beukman, Lu, et al. | 2024 | ICLR 2025 | 2410.23208 |
| pi0 | π0: A Vision-Language-Action Flow Model for General Robot Control | Black, Brown, Driess, et al. | 2024 | RSS 2025 | 2410.24164 |

Read on 2026-11-11 (abstracts on the NeurIPS 2026 virtual site) and now cited:
- Kurapati, Raju, Saini, Gouru, "When Delay Meets Distribution Shift: Evaluating Asynchronous Vision-Language-Action Policies" (https://neurips.cc/virtual/2026/162917). Fixed pi0.5 checkpoint on LIBERO and LIBERO-Plus, naive async against RTC with +200 ms delay; action coverage, not distribution shift, drives the failures. No re-query trigger. Does not overlap C1 or C2.
- Bysani, "Rank-Preserving, Threshold-Breaking: Post-Training Silently Decalibrates Inherited Safety Monitors in VLA Policies" (https://neurips.cc/virtual/2026/162893). Conformal failure-probe thresholds lose coverage (0.77 to 0.41 against 0.90) after 4-bit quantization while AUC is unchanged; a label-free realignment restores it. Same kind of shift as C1 but caused by a model change, not by the trigger's own feedback. Supports, does not pre-empt, C1.

## G10 venue check (2026-11-11)

Every entry that was marked UNVERIFIED above was checked against the publisher's listing:

| Key | Venue | Source |
|---|---|---|
| BID | ICLR 2025 | https://iclr.cc/virtual/2025/poster/28245 |
| IQT | ICLR 2025 | https://iclr.cc/virtual/2025/poster/29247 |
| SemiBandit | ICML 2025, PMLR 267 | https://proceedings.mlr.press/v267/ge25a.html |
| ACI | NeurIPS 2021 | https://proceedings.neurips.cc/paper/2021/hash/0d441de75945e5acbc865406fc9a2559-Abstract.html |
| Lei | JASA 113(523):1094–1111, 2018 | https://ideas.repec.org/a/taf/jnlasa/v113y2018i523p1094-1111.html |
| ACT | RSS 2023 | https://roboticsproceedings.org/rss19/p016.html |
| Diffusion Policy | RSS 2023 | https://roboticsproceedings.org/rss19/p026.html |

Titles and author lists were checked on the arXiv abstract pages. The 2026 preprints keep their
arXiv identifiers, which were fetched when NOVELTY.md was written.
