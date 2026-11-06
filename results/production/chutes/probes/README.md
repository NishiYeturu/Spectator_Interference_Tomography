# Pre-registration probes of the one-year trace (Study P4)

The scripts that made the reads listed in `docs/PROTOCOL_P4.md` section 0, kept as a record (they
were run once, from a scratch directory, before registration; they are not maintained code):

- `footer_probe.py`: the Parquet footers of all 45 shards (row groups and their start-time ranges).
- `dev_counts.py`: per model (`chute_id`), endpoint and day of the development days 282-323, the
  number of requests and the number with a finite, non-negative TTFT (`dev_counts.parquet`).
- `test_counts.py`: per model, endpoint and day of the TEST days 324-366, the number of requests,
  from `function_name`, `chute_id` and `started_at` only (`test_counts.parquet`).

The strata rule of the protocol (section 4, item 4) is recomputed from the two tables by
`python -m experiments.production.chutes_strata_rule`, which lists every candidate pair in
development-volume order with the rule's verdict (`strata_rule.csv`).

Note (found by the final AI review pass): the TEST-traffic rule counts all requests, including
those without a TTFT, so a stream can pass it with few TTFTs per window (GLM-4.6-TEE: a TEST median
of 33 per 300 s window).
