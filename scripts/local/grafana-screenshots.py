"""Screenshot every provisioned Grafana dashboard of a running stack (real telemetry only).

    python3 scripts/local/grafana-screenshots.py --grafana http://localhost:3000 \
        --out docs/platform/screenshots/compose --from now-45m

Uses the anonymous viewer role; waits for the panels' queries to finish before each capture."""

from __future__ import annotations

import argparse
import json
import time
import urllib.request
from pathlib import Path


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--grafana", default="http://localhost:3000")
    ap.add_argument("--out", required=True)
    ap.add_argument("--from", dest="frm", default="now-45m")
    ap.add_argument("--to", default="now")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(f"{a.grafana}/api/search?type=dash-db") as r:
        boards = json.load(r)
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1600, "height": 1000}, device_scale_factor=2)
        for b in sorted(boards, key=lambda x: x["title"]):
            uid = b["uid"]
            if a.only and uid not in a.only:
                continue
            url = (f"{a.grafana}/d/{uid}?orgId=1&from={a.frm}&to={a.to}&kiosk"
                   "&theme=light&refresh=")  # fmt: skip
            page.goto(url, wait_until="networkidle", timeout=120_000)
            time.sleep(4)
            page.wait_for_load_state("networkidle")
            path = out / f"{uid}.png"
            page.screenshot(path=str(path), full_page=True)
            print(f"{b['title']}: {path}")
        browser.close()


if __name__ == "__main__":
    main()
