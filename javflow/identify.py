"""从文件名识别番号。"""

from __future__ import annotations

import re
from pathlib import Path

from .models import VideoId

#: 不是番号前缀的常见词（分辨率、编码、站点名等）
_BAD_PREFIXES = {
    "hd", "fhd", "uhd", "sd", "avc", "hevc", "x264", "x265", "h264", "h265",
    "mp4", "mkv", "avi", "wmv", "mov", "rmvb", "ts", "m2ts", "iso", "strm",
    "cd", "part", "vol", "disc", "www", "com", "net", "cc", "xyz", "top",
    "thzu", "hhd", "hhd800", "javbus", "javdb", "1080p", "720p", "2160p",
    "4k", "8k", "fps", "aac", "ac3", "dts", "sub", "chs", "cht", "uncensored",
    "leak", "hacked", "ai", "vr", "ppv", "sp", "ex", "new",
}

#: 这些数字是分辨率/编码，不可能是番号序号
_BAD_NUMBERS = {
    "24", "25", "30", "60", "120", "240", "264", "265", "360", "480", "540",
    "720", "960", "1080", "1440", "2160", "4320", "50", "59", "29",
}

_DVD_RE = re.compile(r"(?<![a-z0-9])([a-z]{2,6})[-_ ]?(\d{2,5})(?![a-z0-9])", re.IGNORECASE)
_FC2_RE = re.compile(r"\bfc2(?:ppv)?[-_ ]?(\d{5,8})\b", re.IGNORECASE)
_CID_RE = re.compile(r"(?<![a-z0-9])(\d{2,4})([a-z]{2,6})(\d{3,5})(?![a-z0-9])", re.IGNORECASE)
_BRACKETS_RE = re.compile(r"[\[【(（][^\]】)）]*[\]】)）]")
_SUFFIX_RE = re.compile(r"[-_ ](?:c|ch|uc|uncensored|leak|hd|fhd|4k|60fps)$", re.IGNORECASE)


def _clean_stem(path: Path) -> str:
    stem = path.stem
    stem = _BRACKETS_RE.sub(" ", stem)
    stem = stem.replace("＠", "@").replace("＃", "#")
    stem = _SUFFIX_RE.sub("", stem)
    # 处理紧贴在番号后的字幕/版本后缀，如 SSIS-001ch、ABP-123uc
    stem = re.sub(r"(?<=[0-9])(?:ch|uc|c)(?![a-z])", "", stem, flags=re.IGNORECASE)
    return stem


def _normalize(prefix: str, digits: str) -> str:
    prefix = prefix.upper()
    number = digits.lstrip("0") or "0"
    if len(number) < 3:  # 常见番号保留三位，如 SSIS-001
        number = number.zfill(3)
    return f"{prefix}-{number}"


def identify(path: Path | str) -> VideoId | None:
    """从文件名解析番号；识别不到时返回 ``None``。"""
    path = Path(path)
    stem = _clean_stem(path)

    match = _FC2_RE.search(stem)
    if match:
        return VideoId(num=f"FC2-{match.group(1)}", raw=path.stem, kind="fc2")

    # DMM 的 cid（如 118abp00123）先转成 DVD 番号
    match = _CID_RE.search(stem)
    if match:
        prefix, digits = match.group(2), match.group(3)
        if prefix.lower() not in _BAD_PREFIXES and digits not in _BAD_NUMBERS:
            return VideoId(num=_normalize(prefix, digits), raw=path.stem, kind="cid")

    for match in _DVD_RE.finditer(stem):
        prefix, digits = match.group(1), match.group(2)
        if prefix.lower() in _BAD_PREFIXES or digits in _BAD_NUMBERS:
            continue
        if len(digits) < 3:
            continue
        return VideoId(num=_normalize(prefix, digits), raw=path.stem, kind="dvd")
    return None
