"""Convert the coding-agent archives again and compare with the call tables the analysis read.

    python -m experiments.reverify.ghcp_conversion

Each published archive is first checked against its committed SHA-256 (``provenance.verify``),
then converted into a scratch folder next to the registered conversion, archive by archive. Every
call table must equal the one in ``data/external/ghcp/calls_all`` (which the registered TEST run
and ``rerun-ghcp-from-raw-data`` read), and the conversion record must equal
``results/production/ghcp/convert_all.json``. With the re-run, this covers the whole chain from
the published archives to the committed results. The scratch folder is removed afterwards.

It runs in a process of its own (``scripts/verify_all.py`` check ``ghcp-conversion-from-archives``):
converting an archive takes a few GB, which Python keeps after the conversion, and the next check's
coding-agent analysis at 60 s windows needs about 5 GB itself (finding N51).
"""

from __future__ import annotations

import json
import shutil
import sys

import pandas as pd

from experiments.data import REPO
from experiments.production import ghcp

SCRATCH = "calls_all_verify"
RECORD = REPO / "results" / "production" / "ghcp" / "convert_all.json"


def main() -> int:
    ok, record = True, {}
    try:
        for date in ghcp.DATES:  # one at a time: an archive's calls take a few GB in memory
            record[date] = ghcp.convert(date, None, SCRATCH)
            fresh = pd.read_parquet(ghcp.RAW / SCRATCH / f"date={date}.parquet")
            used = pd.read_parquet(ghcp.RAW / "calls_all" / f"date={date}.parquet")
            same = fresh.equals(used)
            ok &= same
            print(f"{date}: {record[date]['calls']} calls, "
                  f"{'same table' if same else 'TABLE DIFFERS'}", flush=True)  # fmt: skip
    finally:
        shutil.rmtree(ghcp.RAW / SCRATCH, ignore_errors=True)
    committed = json.loads(RECORD.read_text())
    same_record = record == committed
    ok &= same_record
    print(f"conversion record {'matches' if same_record else 'DIFFERS FROM'} "
          f"{RECORD.relative_to(REPO)}")  # fmt: skip
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
