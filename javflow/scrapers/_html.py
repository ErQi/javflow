"""HTML 解析小工具。"""

from __future__ import annotations

import html as html_module
import re

_TAG_RE = re.compile(r"<script[\s\S]*?</script>|<style[\s\S]*?</style>|<[^>]+>")
_SPACE_RE = re.compile(r"[ \t\u00a0]+")


def strip_tags(fragment: str) -> str:
    text = _TAG_RE.sub("\n", fragment)
    text = html_module.unescape(text)
    text = _SPACE_RE.sub(" ", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def first_text(fragment: str) -> str:
    text = strip_tags(fragment)
    return text.splitlines()[0].strip() if text else ""


def attr(tag: str, name: str) -> str:
    match = re.search(rf'{name}\s*=\s*"([^"]*)"', tag)
    return html_module.unescape(match.group(1)) if match else ""
