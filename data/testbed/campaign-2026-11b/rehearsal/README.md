# Campaign B analysis rehearsal (development runs only)

Verbatim copies of two harness logs, committed during the remediation (design review D9) so that
the record of the rehearsal no longer rests on `docs/CHANGES_V2.md` alone. Times are local (MST,
UTC-7) on 2026-11-04; the files are unchanged since they were written (modification times kept).

- `rehearse_b.out`: the rehearsal plan and output. At 23:01:37, between TEST chunks 4 and 5,
  `python -m experiments.campaign_b` ran in a scratch working copy on development runs only:
  TRAIN b-01 to b-03, CAL-A b-05 and b-06, CAL-B b-07, and the CAL-B runs b-08 and b-09 standing
  in for TEST. No TEST run was read. Its numbers (for example an SLO of 4.05 s without b-04) are
  not results.
- `gapb4.out`: the session log that contains it, with the benchmark re-run made at the same time.

The repeat of TRAIN run b-04 was recorded later (23:10-23:30), after TEST runs b-10 to b-19
(`results/remediation/review_split_order.json`).
