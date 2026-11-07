# Superseded inference-knee runs

Kept as they were written; not used for the knee.

- `20261107T141515Z/` (14:15-14:22 UTC, image built from `2e95580`): the load generator reused
  keep-alive connections through `kubectl port-forward`, and 2 of 37 requests at 0.25 requests/s
  and 15 of 67 at 0.5 failed with no response (`ServerDisconnectedError`, HTTP status 0, no
  token) while the TTFT p95 of the others was under 0.4 s. The failures were the tunnel's, not
  the server's (through the gateway, in-cluster, E1 counted 1 such failure in 4,550 requests), but
  they exceeded the 0.5% failure limit, so the sweep stopped after two rates. The knee is measured
  again with one connection per request (`sit loadgen --no-keepalive`).
