"""控制台实时进度：让长时间运行的上游程序不再“看起来卡住”。"""

from __future__ import annotations

import shutil
import sys
import threading
import time
import unicodedata


def display_width(text: str) -> int:
    """粗略计算终端显示宽度（CJK 字符按 2 列）。"""
    width = 0
    for char in text:
        width += 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
    return width


def truncate_display(text: str, limit: int) -> str:
    """按显示宽度截断，超出部分用省略号。"""
    if display_width(text) <= limit:
        return text
    result: list[str] = []
    used = 0
    for char in text:
        width = 2 if unicodedata.east_asian_width(char) in {"W", "F"} else 1
        if used + width > limit - 1:
            break
        result.append(char)
        used += width
    return "".join(result) + "…"


class LiveStatus:
    """单行原地刷新的进度条。

    - 终端（TTY）：``\\r`` 原地刷新，显示“前缀 + 当前动作 + 已用秒数”；
    - 重定向/管道：每 3 秒输出一行，避免刷屏；
    - 即使上游静默，也会按秒刷新已用时间，明确“仍在运行”。
    """

    def __init__(self, prefix: str, *, stream=None, min_interval: float = 0.35) -> None:
        self.prefix = prefix
        self.stream = stream or sys.stdout
        self.tty = bool(getattr(self.stream, "isatty", lambda: False)())
        self.min_interval = min_interval
        self._text = "等待上游输出……"
        self._started = time.monotonic()
        self._last_render = 0.0
        self._last_second = -1
        self._width = max(40, shutil.get_terminal_size((100, 20)).columns)
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._printed = False
        self._thread = threading.Thread(target=self._loop, name="javflow-live", daemon=True)
        self._thread.start()
        if self.tty:
            self._render(force=True)

    # ------------------------------------------------------------ 对外

    def update(self, text: str) -> None:
        """更新当前动作（如“正在导入：xxx”）。"""
        cleaned = " ".join(str(text).split())
        if not cleaned:
            return
        with self._lock:
            self._text = cleaned
        self._render()

    def close(self) -> None:
        """结束刷新；TTY 下清除该行，避免残留。"""
        self._stop.set()
        self._thread.join(timeout=1)
        if self.tty:
            try:
                self.stream.write("\r" + " " * (self._width - 1) + "\r")
                self.stream.flush()
            except (OSError, ValueError):
                pass
        else:
            if not self._printed:
                self._render(force=True)
            try:
                self.stream.write("\n")
                self.stream.flush()
            except (OSError, ValueError):
                pass

    # ------------------------------------------------------------ 内部

    def _loop(self) -> None:
        while not self._stop.wait(0.5):
            self._render()

    def _line_text(self) -> str:
        elapsed = int(time.monotonic() - self._started)
        return f"  {self.prefix} {self._text}（{elapsed}s）"

    def _render(self, *, force: bool = False) -> None:
        now = time.monotonic()
        second = int(now - self._started)
        with self._lock:
            text = self._text
        if not self.tty:
            # 管道场景：动作变化至少间隔 1 秒输出；长时间无变化时每 5 秒报一次耗时
            changed = text != getattr(self, "_last_text", "")
            if not force:
                if changed and now - self._last_render < 1.0:
                    return
                if not changed and now - self._last_render < 5.0:
                    return
            self._last_text = text
            self._last_render = now
            self._printed = True
            try:
                self.stream.write(self._line_text() + "\n")
                self.stream.flush()
            except (OSError, ValueError):
                pass
            return

        if not force and now - self._last_render < self.min_interval:
            return
        if not force and second == self._last_second and text == getattr(self, "_last_text", ""):
            return
        self._last_render = now
        self._last_second = second
        self._last_text = text
        line = truncate_display(self._line_text(), self._width - 2)
        padding = max(0, self._width - 1 - display_width(line))
        try:
            self.stream.write("\r" + line + " " * padding)
            self.stream.flush()
        except (OSError, ValueError):
            pass
