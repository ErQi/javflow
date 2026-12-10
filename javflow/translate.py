"""标题与简介翻译：Google 免费接口 / OpenAI 兼容接口 / 关闭。"""

from __future__ import annotations

import logging
import re

from .http import HttpClient

logger = logging.getLogger("javflow.translate")

_GOOGLE_URL = "https://translate.googleapis.com/translate_a/single"
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?])")


class Translator:
    """按行/句切分翻译，失败时保留原文。"""

    def __init__(
        self,
        client: HttpClient,
        *,
        engine: str = "google",
        target: str = "zh-CN",
        openai_url: str = "",
        openai_api_key: str = "",
        openai_model: str = "",
    ) -> None:
        self.client = client
        self.engine = (engine or "none").lower()
        self.target = target or "zh-CN"
        self.openai_url = openai_url
        self.openai_api_key = openai_api_key
        self.openai_model = openai_model or "gpt-4o-mini"
        self._cache: dict[str, str] = {}

    def translate(self, text: str) -> str:
        text = (text or "").strip()
        if not text or self.engine == "none":
            return text
        if text in self._cache:
            return self._cache[text]
        try:
            if self.engine == "openai":
                translated = self._openai(text)
            else:
                translated = self._google(text)
        except Exception as exc:  # noqa: BLE001 - 翻译失败保留原文
            logger.warning("翻译失败，保留原文：%s", exc)
            translated = text
        self._cache[text] = translated
        return translated

    # ------------------------------------------------------------ 引擎

    def _google(self, text: str) -> str:
        parts: list[str] = []
        for chunk in _chunks(text, 1500):
            response = self.client.get(
                _GOOGLE_URL,
                params={"client": "gtx", "sl": "auto", "tl": self.target, "dt": "t", "q": chunk},
            )
            data = response.json()
            segments = data[0] if isinstance(data, list) and data else []
            parts.append("".join(seg[0] for seg in segments if seg and seg[0]))
        return "".join(parts).strip() or text

    def _openai(self, text: str) -> str:
        if not self.openai_url or not self.openai_api_key:
            raise RuntimeError("未配置 OpenAI 兼容接口地址或密钥")
        prompt = f"把下面的日文翻译成简体中文，只输出译文：\n{text}"
        response = self.client.post_json(
            self.openai_url,
            {
                "model": self.openai_model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
            },
            headers={"Authorization": f"Bearer {self.openai_api_key}"},
        )
        data = response.json()
        return data["choices"][0]["message"]["content"].strip()


def needs_translation(text: str) -> bool:
    """日文（含假名）或非中文文本需要翻译；已是中文则跳过。"""
    if not text:
        return False
    if re.search(r"[\u3040-\u30ff]", text):
        return True
    return not re.search(r"[\u4e00-\u9fff]", text)


def _chunks(text: str, limit: int) -> list[str]:
    sentences = [part for part in _SENTENCE_SPLIT.split(text) if part]
    chunks: list[str] = []
    current = ""
    for sentence in sentences:
        if len(current) + len(sentence) > limit and current:
            chunks.append(current)
            current = sentence
        else:
            current += sentence
    if current:
        chunks.append(current)
    return chunks or [text[:limit]]
