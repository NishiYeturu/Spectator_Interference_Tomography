"""Recompute Study P4's strata rule from the archived pre-registration counts.

    python -m experiments.production.chutes_strata_rule

The rule (``docs/PROTOCOL_P4.md`` section 4, item 4): a (model, streaming endpoint) pair is
eligible if it has at least 5,760 requests with a TTFT on every development day (282-323) and at
least 5,760 requests on at least 39 of the 43 TEST days (counted from start times only); the six
eligible pairs with the most development requests with a TTFT are registered. Inputs:
``results/production/chutes/probes/{dev,test}_counts.parquet``. Output: ``strata_rule.csv`` in the
same folder, every pair in development-volume order with its verdict.
"""

from __future__ import annotations

import pandas as pd

from experiments.data import REPO
from experiments.production.chutes import STRATA

PROBES = REPO / "results" / "production" / "chutes" / "probes"
FLOOR, DEV_DAYS, TEST_MIN_DAYS = 5760, 42, 39


def main() -> None:
    dev = pd.read_parquet(PROBES / "dev_counts.parquet")
    test = pd.read_parquet(PROBES / "test_counts.parquet")
    dev = dev[dev["fn"].isin(["chat_stream", "completion_stream"])]
    g = dev.groupby(["chute_id", "fn"])
    tab = pd.DataFrame({
        "dev_ok": g["n_ok"].sum(),
        "dev_days_at_floor": g["n_ok"].apply(lambda s: int((s >= FLOOR).sum())),
    }).reset_index()  # fmt: skip
    t = test[test["n"] >= FLOOR].groupby(["chute_id", "fn"]).size().rename("test_days_at_floor")
    tab = tab.merge(t.reset_index(), how="left").fillna({"test_days_at_floor": 0})
    tab["eligible"] = (tab["dev_days_at_floor"] == DEV_DAYS) & (
        tab["test_days_at_floor"] >= TEST_MIN_DAYS
    )
    tab = tab.sort_values("dev_ok", ascending=False).reset_index(drop=True)
    chosen = tab[tab["eligible"]].head(6)
    tab["registered"] = tab.index.isin(chosen.index)
    tab.to_csv(PROBES / "strata_rule.csv", index=False)
    reg = {(c, "chat_stream") for _tag, c, *_ in STRATA}
    got = set(zip(chosen["chute_id"], chosen["fn"], strict=True))
    print(tab.head(15).to_string())
    print("matches the registered strata:", got == reg)


if __name__ == "__main__":
    main()
