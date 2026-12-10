"""触发 Emby 扫描并等到真正结束，然后统计人员与影片。"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.config import load_settings  # noqa: E402
from javflow.emby import EmbyClient  # noqa: E402

settings = load_settings()
client = EmbyClient(settings.emby.host, settings.emby.api_key)
library = client.find_library(settings.library_dir)

task = client._scan_task()
print("state:", task.get("State"), "progress:", task.get("CurrentProgressPercentage"))
if task.get("State") != "Idle":
    print("扫描进行中，等待结束…")
else:
    client.trigger_refresh()
    print("已触发扫描")

deadline = time.time() + 1200
last = None
while time.time() < deadline:
    task = client._scan_task()
    state = task.get("State")
    progress = task.get("CurrentProgressPercentage")
    if (state, progress) != last:
        print(f"  {time.strftime('%H:%M:%S')} state={state} progress={progress}")
        last = (state, progress)
    if state == "Idle":
        break
    time.sleep(5)

persons = client.persons(library.id)
payload = client._request("/Items", params={
    "ParentId": library.id, "Recursive": "true", "IncludeItemTypes": "Movie",
    "Limit": 1, "Fields": "Path",
})
print(f"人员 {len(persons)}；影片 {payload.get('TotalRecordCount')}")
