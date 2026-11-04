# Datasets of SIT v0.2: what each one is, and what it can show

Every result in v0.2 names its dataset and that dataset's **evidence class**:

- **Production-measured**: latencies recorded by a production system for real users. Shows how
  SIT behaves on real latency streams; cannot attribute a slowdown to a cause.
- **Production-derived replay**: arrivals and request sizes from a production trace, replayed
  through a server we ran. The latencies are our server's, not the production system's.
- **Controlled testbed**: our server, our load, our injected interference. The cause of each
  disturbance is known; the setting is small and artificial.
- **Synthetic**: simulated latencies; used only to check correctness and theory.

| Dataset | Evidence class | Latency measured | Measurement point | Used in | Status |
|---|---|---|---|---|---|
| CPU testbed, Campaign A (v0.1) | Controlled testbed, Azure 2023 arrivals replayed | TTFT | Client on the server host | v0.1 H1-H5 (pre-registered) | Done, unchanged |
| CPU testbed, Campaign B | Controlled testbed, Azure 2023 arrivals replayed | TTFT | Client on the server host | HB1-HB5 (`PROTOCOL_B.md`) | Running |
| RCAEval RE2 OB/TT (v0.1) | Benchmark fault injection on microservice testbeds | End-to-end request latency | Entry spans | v0.1 addendum A (exploratory) | Done, unchanged |
| FreeInference Agentic Trace | **Production-measured** | TTFT | Inference gateway | `PROTOCOL_P.md` | In progress |
| BurstGPT v2.0 | **Production-measured** | End-to-end (submission to final token); *not* TTFT | Service logs | `PROTOCOL_P.md` | Planned |
| GenAI image serving trace (2026) | **Production-measured**, diffusion models (not LLM) | End-to-end, inference, queue (separately) | Gateway and pods | Cross-workload study | Access being checked |
| Synthetic scenarios | Synthetic | -- | -- | Theory checks, property tests | Done (v0.1), extended |

Azure 2023 is the arrival trace of both CPU campaigns; v0.2 does not count it as new evidence.
Sections below are filled as each adapter is validated: source, revision and checksums, license
and citation, schema as verified, field meanings, exclusions, strata, splits, and the deviations
from the original SIT definitions.
