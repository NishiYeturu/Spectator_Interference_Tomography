"""Save the monitor's operating records before an operation that replaces its state (a restore
drill, a reset): its incidents, its status, the action audit log and the newest window outputs,
copied from the running monitor on the local cluster. `ownership_report.py --saved <dir>` merges
such a copy with the live records, counting each incident and each audit record once.

    python3 scripts/ops/save_monitor_records.py results/operations/kind-2026-11-07/<name>

Nothing is typed by hand; a record that cannot be read stops the script (exit 1) rather than
leaving an empty file that would look like "no incidents".
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "drills"))
import drill as d

FILES = {"actions.jsonl": "/var/lib/sit/audit/actions.jsonl",
         "windows.ndjson": "/var/lib/sit/outputs/windows.ndjson"}  # fmt: skip


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__, file=sys.stderr)
        return 2
    keep = Path(sys.argv[1])
    keep.mkdir(parents=True, exist_ok=True)
    for name, path in FILES.items():
        (keep / name).write_text(d.kubectl("exec", "monitor-0", "--", "cat", path))
    fw = d.Forwards()
    fw.ensure()
    try:
        for name, api in (
            ("incidents.json", "/v1/incidents"),
            ("monitor-status.json", "/v1/status"),
        ):
            got = d.monitor(api)
            if got is None:
                print(f"error: could not read {api} from the monitor", file=sys.stderr)
                return 1
            (keep / name).write_text(json.dumps(got, indent=1))
    finally:
        fw.close()
    print(json.dumps({"saved": str(keep), "at": d.iso(d.now()),
                      "files": {p.name: p.stat().st_size for p in sorted(keep.iterdir())}}))  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
