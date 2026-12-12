"""创建 GitHub Release 并上传 zip（用 git 凭据里的 token）。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = "ErQi/javflow"
VERSION = re.search(r'__version__\s*=\s*"([^"]+)"',
                    Path("javflow/__init__.py").read_text(encoding="utf-8")).group(1)
TAG = f"v{VERSION}"
NAME = f"JavFlow {VERSION}：刮削过程逐部展示标题/简介/演员"
BODY = """\
## 控制台输出：刮削时逐部展示内容

```
[1/2] PPPE-456  桃園怜奈
    标题  PPPE-456 我女朋友的姐姐用她的巨乳和中出来诱惑我
    原名  彼女のお姉さんは巨乳と中出しOKで僕を誘惑 桃園怜奈
    简介  129 字：当我和我最喜欢的女朋友在她家做爱时……我姐姐目睹了我！
    来源 javdb、jav321、fanza   封面 1.2 MB   翻译 标题+简介   2026-11-13
    归档  桃園怜奈\\[PPPE-456] 我女朋友的姐姐用她的巨乳和中出来诱惑我  （9.4s）
```

- 每部影片显示：番号、演员、中文标题、日文原名、简介字数与开头、来源站点、封面大小、翻译了哪些字段、归档路径与耗时
- 单行进度条会依次显示「抓取元数据 → 翻译标题/简介 → 下载封面 → 写 NFO 与封面 → 移动文件」，不再只显示一个番号
- 失败时打印 `[2/2] XXX-123` 和失败原因，文件留在待处理目录

其它：标题自动去掉末尾拼着的演员名；测试 81 项通过。
"""


def token() -> str:
    data = "protocol=https\nhost=github.com\n\n"
    out = subprocess.run(["git", "credential", "fill"], input=data, capture_output=True, text=True)
    for line in out.stdout.splitlines():
        if line.startswith("password="):
            return line.split("=", 1)[1]
    raise SystemExit("找不到 GitHub 凭据")


def api(method: str, url: str, payload: dict | None = None, *, auth: str):
    body = json.dumps(payload).encode() if payload is not None else None
    request = urllib.request.Request(url, data=body, method=method, headers={
        "Authorization": f"Bearer {auth}",
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "javflow-release",
    })
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.loads(response.read() or b"{}")


def main() -> int:
    auth = token()
    try:
        release = api("GET", f"https://api.github.com/repos/{REPO}/releases/tags/{TAG}", auth=auth)
        print("release exists:", release["html_url"])
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        release = api("POST", f"https://api.github.com/repos/{REPO}/releases", {
            "tag_name": TAG,
            "name": NAME,
            "body": BODY,
            "target_commitish": "main",
        }, auth=auth)
        print("created:", release["html_url"])

    asset = Path("dist") / f"JavFlow-{VERSION}-windows-x64.zip"
    assert asset.is_file(), asset
    payload = asset.read_bytes()
    upload_url = release["upload_url"].split("{")[0]
    request = urllib.request.Request(
        f"{upload_url}?name={asset.name}",
        data=payload,
        method="POST",
        headers={
            "Authorization": f"Bearer {auth}",
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/zip",
            "Content-Length": str(len(payload)),
            "User-Agent": "javflow-release",
        },
    )
    with urllib.request.urlopen(request, timeout=600) as response:
        data = json.loads(response.read())
    print("asset:", data.get("name"), data.get("size"), data.get("browser_download_url"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
