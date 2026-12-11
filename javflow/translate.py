"""标题与简介翻译：Google 免费接口 / 本地或兼容 OpenAI 的接口 / 关闭。

翻译前会保护演员名（避免被音译成 Remu Suzumori）、把术语换成分好理解的中文；
翻译后再按日文原文纠正已知机翻错误（见 :mod:`javflow.glossary`）。
"""

from __future__ import annotations

import logging
import re

from .glossary import Glossary
from .http import HttpClient

logger = logging.getLogger("javflow.translate")

_GOOGLE_URL = "https://translate.googleapis.com/translate_a/single"
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?])")
_PLACEHOLDER = re.compile(r"Zk7Qp(\d+)Qq")
_CJK = r"\u3040-\u30ff\u4e00-\u9fff"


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
        local_url: str = "",
        local_model: str = "",
        glossary: Glossary | None = None,
    ) -> None:
        self.client = client
        self.engine = (engine or "none").lower()
        self.target = target or "zh-CN"
        self.openai_url = openai_url
        self.openai_api_key = openai_api_key
        self.openai_model = openai_model or "gpt-4o-mini"
        self.local_url = local_url or "http://127.0.0.1:11434/v1/chat/completions"
        self.local_model = local_model or "qwen2.5:7b"
        self.glossary = glossary or Glossary()
        self._cache: dict[str, str] = {}

    def translate(self, text: str, *, names: list[str] | tuple[str, ...] = (), source: str = "") -> str:
        """翻译一段文本。

        ``names``：需要原样保留的人名（演员名），会被替换成占位符再还原；
        ``source``：日文原文（用于译后纠正），缺省为 ``text``。
        """
        text = (text or "").strip()
        if not text or self.engine == "none":
            return text
        original = source or text
        protected, mapping = _protect_names(text, names)
        key = f"{self.engine}|{protected}"
        if key in self._cache:
            translated = self._cache[key]
        else:
            try:
                if self.engine == "local":
                    translated = self._chat(self.local_url, self.local_model, protected, "", original)
                elif self.engine == "openai":
                    translated = self._openai(protected, original)
                else:
                    translated = self._google(protected)
            except Exception as exc:  # noqa: BLE001 - 翻译失败保留原文
                logger.warning("翻译失败，保留原文：%s", exc)
                translated = protected
            translated = _restore_names(translated, mapping)
            translated = self.glossary.post(translated, original)
            translated = _tidy_spaces(translated)
            self._cache[key] = translated
        return translated

    # ------------------------------------------------------------ 引擎

    def _google(self, text: str) -> str:
        parts: list[str] = []
        for chunk in _chunks(text, 1500):
            response = self.client.get(
                _GOOGLE_URL,
                params={"client": "gtx", "sl": "ja" if re.search(r"[\u3040-\u30ff]", text) else "auto",
                        "tl": self.target, "dt": "t", "q": chunk},
            )
            data = response.json()
            segments = data[0] if isinstance(data, list) and data else []
            parts.append("".join(seg[0] for seg in segments if seg and seg[0]))
        return "".join(parts).strip() or text

    def _openai(self, text: str, source: str = "") -> str:
        if not self.openai_url or not self.openai_api_key:
            raise RuntimeError("未配置 OpenAI 兼容接口地址或密钥")
        return self._chat(self.openai_url, self.openai_model, text, self.openai_api_key, source)

    def _chat(self, url: str, model: str, text: str, api_key: str, source: str = "") -> str:
        hints = self.glossary.hints(source or text)
        prompt = "把下面的日文翻译成简体中文，只输出译文。"
        if hints:
            prompt += "术语按这个译法：" + "、".join(f"{key}={value}" for key, value in hints) + "。"
        prompt += f"\n{text}"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        response = self.client.post_json(
            url,
            {
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.2,
            },
            headers=headers,
        )
        payload = response.json()
        return payload["choices"][0]["message"]["content"].strip()


def _protect_names(text: str, names: list[str] | tuple[str, ...]) -> tuple[str, dict[str, str]]:
    """把人名换成私有区占位符，避免被机翻音译/意译。"""
    mapping: dict[str, str] = {}
    result = text
    for index, name in enumerate(sorted({n.strip() for n in names if n and n.strip()}, key=len, reverse=True)):
        if name and name in result:
            token = f"Zk7Qp{index}Qq"
            result = result.replace(name, token)
            mapping[token] = name
    return result, mapping


def _restore_names(text: str, mapping: dict[str, str]) -> str:
    # 相邻占位符之间补一个顿号，避免两个演员名粘在一起
    text = re.sub(r"(Qq)(?=Zk7Qp)", r"\1、", text)

    def replace(match: re.Match[str]) -> str:
        return mapping.get(match.group(0), "")

    return _PLACEHOLDER.sub(replace, text)


def _tidy_spaces(text: str) -> str:
    """去掉中文与占位符之间多余的空格。"""
    return re.sub(rf"(?<=[{_CJK}])\s+|\s+(?=[{_CJK}])", "", text).strip()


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
