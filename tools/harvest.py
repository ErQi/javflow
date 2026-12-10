"""抓取全库演员/简介缓存（JAV321），可断点续跑。"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.config import load_settings  # noqa: E402
from javflow.http import HttpClient  # noqa: E402
from javflow.tidy import harvest_casts, scan_films  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

settings = load_settings()
films = scan_films(settings.library_dir)
print(f"films={len(films)} nums={len({f.num for f in films if f.num})}", flush=True)

client = HttpClient(
    proxy=settings.network.proxy,
    timeout=settings.network.timeout,
    retries=3,
    interval=2.2,
)


def progress(done: int, total: int, num: str) -> None:
    if done % 20 == 0 or done == total:
        print(f"[{done}/{total}] {num}", flush=True)


records = harvest_casts(films, client, Path(".cache/jav321"), progress=progress)
found = sum(1 for r in records.values() if r.get("found"))
print(f"done={len(records)} found={found} missing={len(records) - found}", flush=True)
missing = [num for num, r in records.items() if not r.get("found")]
print("missing:", ",".join(sorted(missing)[:80]), flush=True)
