import json, sys, time
import fsspec, pyarrow.parquet as pq
REV = "85722e694bf7bb8a5a5ccdf70424fa5998372467"
URL = "https://huggingface.co/datasets/harvardMadsys/chutes_metadata/resolve/%s/data/trace/train-%05d-of-00045.parquet"
out = {}
fs = fsspec.filesystem("http")
for i in [int(a) for a in sys.argv[1:]] or range(45):
    t0 = time.time()
    with fs.open(URL % (REV, i), "rb", block_size=1 << 20) as fh:
        md = pq.ParquetFile(fh).metadata
    sch = md.schema.to_arrow_schema()
    col = {md.schema.column(j).name: j for j in range(md.num_columns)}
    rgs = []
    for r in range(md.num_row_groups):
        rg = md.row_group(r)
        st = rg.column(col["started_at"]).statistics
        rgs.append({"rows": rg.num_rows, "started_min": str(st.min) if st and st.has_min_max else None,
                    "started_max": str(st.max) if st and st.has_min_max else None})
    out[i] = {"rows": md.num_rows, "row_groups": md.num_row_groups, "schema": str(sch).replace("\n", "; "),
              "first": rgs[0], "last": rgs[-1], "created_by": md.created_by, "secs": round(time.time() - t0, 1)}
    print(i, md.num_rows, md.num_row_groups, rgs[0]["started_min"], rgs[-1]["started_max"], out[i]["secs"], flush=True)
json.dump(out, open("footers.json", "w"), indent=1)
