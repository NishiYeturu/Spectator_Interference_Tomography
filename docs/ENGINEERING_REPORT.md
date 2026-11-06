# Engineering measurements, final pass (2026-11-06)

Measured on the authoring host (2 vCPUs, Intel Xeon at 2.1 GHz, Python 3.13), otherwise idle, by
`python -m experiments.bench_e2e` (results in `results/bench/e2e_chutes.json`) and, for the
earlier micro-benchmarks, `python -m experiments.bench` (`results/bench/*.csv`). Timings are this
machine's; nothing in the paper's scientific results depends on them.

## 1. Streaming the busiest production stream (new)

Three TEST days of the one-year trace's busiest stream (DeepSeek-V3-0324: 2,307,040 requests with
a TTFT, 864 windows of 300 s) replayed in observation order through the library's streaming path,
with SIT-forecast fitted on the TRAIN days in its registered configuration and a delayed-feedback
tracker calibrated on CAL-B. Timing pass with preallocated arrays and garbage collection on; memory
from a separate untimed pass.

| Step | p50 | p95 | p99 | p99.9 | max |
|---|---|---|---|---|---|
| `StreamingWindower.add`, per request | 0.78 us | 0.97 us | 1.34 us | 11.7 us | 300 us |
| `Detector.update`, per 300 s window | 47 us | 71 us | 94 us | 188 us | 188 us |

- Throughput: 847,000 requests per second on one core, including the timers; the three days took
  2.7 s, a real-time factor of about 95,000. The stream's own rate is about 9 requests per second.
- Memory: the monitor's peak traced allocation during the replay was 0.02 MiB (bounded sketch
  windows and the detector's state; the earlier benchmark measured 1.7 kB of pickled detector
  state and about 1 kB of resident memory per extra stream at 10,000 streams).
- No request arrived after its window had closed (0 dropped as late); 230 alarms were raised.

## 2. Where the offline evaluation spends its time (new)

`cProfile` of the registered evaluation of one stratum (GLM-4.6-TEE's development days, all ten
detectors, five rules, five targets): 60 s in all. Half is the TEST replay of every detector and
rule (`run_test`, 30 s) and most of the rest configuration selection and fitting (22 s each); the
dominant cost inside both is the per-window Python update of the detectors' features
(`feature_matrix` and `Detector.update`, 17 s). The registered TEST run of the six strata took
8 minutes at 300 s windows; the 60 s sensitivity run with its analyses took 39 minutes, while
other jobs shared the host.

## 3. Earlier micro-benchmarks (unchanged, for reference)

| Benchmark | Result |
|---|---|
| Window update, SIT-forecast with the tracker, 20,000 windows x 5 | p50 about 20 us, p99 about 53 us |
| Request ingestion into DDSketch windows, 200,000 requests x 5 | p50 about 0.9 us, p99 about 1.9 us |
| 10,000 detectors updated round-robin | 227 ms per round; about 1 kB resident memory per stream |
| Sketch against exact decisions (HB5's measure, FreeInference) | `results/bench/sketch_agreement.csv` |

## 4. What the measurements justify

No optimization. The online path is five orders of magnitude faster than the busiest production
stream needs, and its memory is bounded and small, so a faster or leaner implementation would buy
nothing an operator would notice. The offline evaluation's cost is the per-window Python loop; it
could be vectorized, but the evaluation deliberately runs the same streaming code that would run
in production, so that the registered results test the deployed code path, and its total cost
(minutes per study) does not block anything. A rewrite in another language was not considered
(the directive excludes adding one for its own sake). What the measurements do not cover: a real
deployment's ingestion path (network, serialization), many streams sharing one process under
contention, and GPU-side telemetry.
