"""子进程执行：统一的 cwd、stdin、超时与进程树终止。"""

from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path

_ANSI_ESCAPE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_CREATE_NEW_PROCESS_GROUP = 0x00000200


@dataclass(frozen=True)
class RunResult:
    """一次子进程执行的结果。"""

    code: int
    output: str
    timed_out: bool
    duration: float


def decode_bytes(data: bytes) -> str:
    """按 UTF-8 → GBK 逐行解码，兼容上游把 stdout(UTF-8) 与 tqdm(stderr, GBK) 混在一起。"""
    lines: list[str] = []
    for raw_line in data.split(b"\n"):
        for encoding in ("utf-8", "gbk", "cp936"):
            try:
                lines.append(raw_line.decode(encoding))
                break
            except UnicodeDecodeError:
                continue
        else:
            lines.append(raw_line.decode("utf-8", errors="replace"))
    return "\n".join(lines)


def _clean(text: str) -> str:
    """去掉 ANSI 控制序列与滚动回车，便于写入日志。"""
    return _ANSI_ESCAPE.sub("", text).replace("\r", "\n")


def _fmt_duration(seconds: float) -> str:
    total = int(seconds)
    minutes, secs = divmod(total, 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        return f"{hours}小时{minutes}分{secs}秒"
    if minutes:
        return f"{minutes}分{secs}秒"
    return f"{secs}秒"


def kill_process_tree(proc: subprocess.Popen) -> None:
    """终止子进程及其全部子进程（Windows 用 taskkill /T）。"""
    try:
        if os.name == "nt":
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=15,
                check=False,
            )
        else:
            proc.kill()
    except Exception:  # noqa: BLE001 - 终止失败不能再抛，交给上层超时处理
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def run_command(
    argv: list[str],
    *,
    cwd: Path,
    timeout: int,
    log: logging.Logger,
    heartbeat: float = 30.0,
    env: dict[str, str] | None = None,
) -> RunResult:
    """执行命令并收集输出。

    - ``stdin`` 接 NUL：上游的 ``pause``/``input`` 会立即返回，不会卡死无人值守运行；
    - 超时后终止整棵进程树（JavSP 的封面下载没有超时，可能永久阻塞）；
    - 输出按字节累积后统一解码，避免多字节字符被截断。
    """
    command = [str(item) for item in argv]
    log.debug("执行命令：%s（cwd=%s，超时=%ss）", " ".join(command), cwd, timeout)
    creationflags = _CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    try:
        proc = subprocess.Popen(
            command,
            cwd=str(cwd),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
            env=env,
        )
    except OSError as exc:
        raise RuntimeError(f"无法启动 {command[0]}：{exc}") from exc

    chunks: list[bytes] = []

    def _reader() -> None:
        assert proc.stdout is not None
        while True:
            chunk = proc.stdout.read(8192)
            if not chunk:
                break
            chunks.append(chunk)

    reader = threading.Thread(target=_reader, name="javflow-runner", daemon=True)
    reader.start()

    started = time.monotonic()
    timed_out = False
    while True:
        try:
            proc.wait(timeout=heartbeat)
            break
        except subprocess.TimeoutExpired:
            elapsed = time.monotonic() - started
            if timeout > 0 and elapsed >= timeout:
                timed_out = True
                log.warning("子进程超过 %ss 未结束，正在终止：%s", timeout, command[0])
                kill_process_tree(proc)
                try:
                    proc.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    pass
                break
            log.info("上游程序运行中……已用 %s", _fmt_duration(elapsed))

    reader.join(timeout=10)
    if proc.stdout is not None:
        proc.stdout.close()
    duration = time.monotonic() - started
    output = _clean(decode_bytes(b"".join(chunks)))
    for line in output.splitlines():
        if line.strip():
            log.debug("[上游] %s", line)
    code = proc.returncode if proc.returncode is not None else -1
    log.debug("命令结束：%s，退出码=%s，耗时=%s", command[0], code, _fmt_duration(duration))
    return RunResult(code=code, output=output, timed_out=timed_out, duration=duration)
