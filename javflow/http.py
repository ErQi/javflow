"""HTTP 客户端：本地代理、重试、限速与 gzip，不依赖第三方库。"""

from __future__ import annotations

import gzip
import json
import random
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Callable


class HttpError(RuntimeError):
    """网络请求失败。"""


@dataclass
class Response:
    url: str
    status: int
    content: bytes
    headers: dict[str, str]

    @property
    def text(self) -> str:
        charset = ""
        content_type = self.headers.get("content-type", "")
        if "charset=" in content_type:
            charset = content_type.split("charset=")[-1].split(";")[0].strip()
        for encoding in (charset, "utf-8", "gbk"):
            if not encoding:
                continue
            try:
                return self.content.decode(encoding)
            except (UnicodeDecodeError, LookupError):
                continue
        return self.content.decode("utf-8", errors="replace")

    def json(self) -> object:
        return json.loads(self.text)


Transport = Callable[[urllib.request.Request, float], Response]


class HttpClient:
    """带代理与限速的简单客户端。

    - ``proxy``：支持 ``http://host:port``（本地 Clash/V2Ray 的 HTTP 入口）；
    - 429/5xx/网络错误按指数退避重试，最多 ``retries`` 次；
    - 相邻请求至少间隔 ``interval`` 秒，避免触发站点风控。
    """

    def __init__(
        self,
        *,
        proxy: str | None = None,
        timeout: float = 20.0,
        retries: int = 2,
        interval: float = 1.2,
        user_agent: str = (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
        ),
        transport: Transport | None = None,
    ) -> None:
        self.proxy = proxy or None
        self.timeout = timeout
        self.retries = max(0, retries)
        self.interval = max(0.0, interval)
        self.user_agent = user_agent
        self._transport = transport or self._default_transport
        self._last_request = 0.0
        self._rate_lock = threading.Lock()

    # ------------------------------------------------------------ 对外

    def get(self, url: str, *, params: dict[str, str] | None = None, headers: dict[str, str] | None = None) -> Response:
        if params:
            url = f"{url}{'&' if '?' in url else '?'}{urllib.parse.urlencode(params)}"
        return self._request(url, data=None, headers=headers)

    def post(self, url: str, data: dict[str, str], *, headers: dict[str, str] | None = None) -> Response:
        return self._request(url, data=data, headers=headers)

    def post_json(self, url: str, payload: dict, *, headers: dict[str, str] | None = None) -> Response:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        merged = {"Content-Type": "application/json", **(headers or {})}
        return self._raw_request(url, body=body, headers=merged)

    def get_bytes(self, url: str) -> bytes:
        return self.get(url).content

    # ------------------------------------------------------------ 内部

    def _request(self, url: str, *, data: dict[str, str] | None, headers: dict[str, str] | None) -> Response:
        body = urllib.parse.urlencode(data).encode() if data is not None else None
        return self._raw_request(url, body=body, headers=headers)

    def _raw_request(self, url: str, *, body: bytes | None, headers: dict[str, str] | None) -> Response:
        last_error: Exception | None = None
        for attempt in range(self.retries + 1):
            self._wait()
            request = urllib.request.Request(
                url,
                data=body,
                method="POST" if body is not None else "GET",
                headers={
                    "User-Agent": self.user_agent,
                    "Accept": "text/html,application/json,*/*",
                    "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8",
                    "Accept-Encoding": "gzip",
                    **(headers or {}),
                },
            )
            try:
                return self._transport(request, self.timeout)
            except urllib.error.HTTPError as exc:
                last_error = exc
                if exc.code == 429 or 500 <= exc.code < 600:
                    self._backoff(attempt)
                    continue
                raise HttpError(f"HTTP {exc.code}：{url}") from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                last_error = exc
                self._backoff(attempt)
                continue
        raise HttpError(f"请求失败（已重试 {self.retries} 次）：{url}：{last_error}")

    def _wait(self) -> None:
        if self.interval <= 0:
            return
        with self._rate_lock:
            elapsed = time.monotonic() - self._last_request
            if elapsed < self.interval:
                time.sleep(self.interval - elapsed)
            self._last_request = time.monotonic()

    @staticmethod
    def _backoff(attempt: int) -> None:
        delay = min(30.0, 2.0 * (2**attempt)) + random.uniform(0, 0.8)
        time.sleep(delay)

    def _default_transport(self, request: urllib.request.Request, timeout: float) -> Response:
        handlers: list[urllib.request.BaseHandler] = []
        if self.proxy:
            handlers.append(urllib.request.ProxyHandler({"http": self.proxy, "https": self.proxy}))
        else:
            handlers.append(urllib.request.ProxyHandler({}))
        opener = urllib.request.build_opener(*handlers)
        try:
            with opener.open(request, timeout=timeout) as response:
                raw = response.read()
                headers = {key.lower(): value for key, value in response.headers.items()}
                if headers.get("content-encoding", "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                return Response(
                    url=response.geturl(),
                    status=response.status,
                    content=raw,
                    headers=headers,
                )
        except urllib.error.HTTPError as exc:
            raise exc
