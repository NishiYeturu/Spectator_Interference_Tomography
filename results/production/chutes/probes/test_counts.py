"""TEST-period traffic counts (no latency column read). Adapted from the development discovery for the one-year trace: per chute and day, request counts,
endpoints, and TTFT availability. Reads only row groups that end before day 324 (TEST starts
there in the draft design); rows on or after day 324 in a boundary row group are dropped
immediately after decoding, before any statistic is computed."""
import sys, time, json
from concurrent.futures import ThreadPoolExecutor
import numpy as np, pandas as pd, fsspec, pyarrow.parquet as pq, pyarrow.compute as pc

REV = "85722e694bf7bb8a5a5ccdf70424fa5998372467"
URL = "https://huggingface.co/datasets/harvardMadsys/chutes_metadata/resolve/%s/data/trace/train-%05d-of-00045.parquet"
DAY = 86400.0
T_LO, T_HI = 324 * DAY, 367 * DAY  # TEST days [324, 367): request counts only, no TTFT
COLS = ["function_name", "chute_id", "started_at"]
fs = fsspec.filesystem("http")

def rg_ranges(i):
    with fs.open(URL % (REV, i), "rb", block_size=1 << 20) as fh:
        md = pq.ParquetFile(fh).metadata
    col = {md.schema.column(j).name: j for j in range(md.num_columns)}["started_at"]
    out = []
    for r in range(md.num_row_groups):
        st = md.row_group(r).column(col).statistics
        lo = st.min.timestamp() if hasattr(st.min, "timestamp") else None
        out.append((r, pd.Timestamp(st.min).value / 1e9, pd.Timestamp(st.max).value / 1e9))
    return out

def read_rg(i, r):
    for attempt in range(4):
        try:
            with fs.open(URL % (REV, i), "rb", block_size=8 << 20, cache_type="none") as fh:
                tb = pq.ParquetFile(fh).read_row_group(r, columns=COLS)
            break
        except Exception as e:
            if attempt == 3: raise
            time.sleep(2 + 3 * attempt)
    df = tb.to_pandas()
    t = df["started_at"].astype("int64").to_numpy() / 1e6
    keep = (t >= T_LO) & (t < T_HI)
    df = df.loc[keep]
    t = t[keep]
    g = pd.DataFrame({"chute_id": df["chute_id"].to_numpy(), "fn": df["function_name"].to_numpy(),
                      "day": np.floor(t / DAY).astype(np.int32)})
    return g.groupby(["chute_id", "fn", "day"]).size().rename("n").reset_index()

if __name__ == "__main__":
    shards = [int(a) for a in sys.argv[1:]]
    parts = []
    for i in shards:
        t0 = time.time()
        rgs = [r for r, lo, hi in rg_ranges(i) if hi >= T_LO and lo < T_HI]
        with ThreadPoolExecutor(4) as ex:
            res = list(ex.map(lambda r: read_rg(i, r), rgs))
        part = pd.concat(res).groupby(["chute_id", "fn", "day"], as_index=False)[["n"]].sum()
        part.to_parquet(f"test_counts_{i:02d}.parquet")
        print(i, len(rgs), "row groups", int(part.n.sum()), "rows", round(time.time() - t0), "s", flush=True)
