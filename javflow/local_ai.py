"""本地 AI（Ollama / LM Studio / 任意 OpenAI 兼容服务）调用：翻译与术语挖掘。

约定接口为 OpenAI 兼容的 ``/v1/chat/completions``，默认指向本机 Ollama：
``http://127.0.0.1:11434/v1/chat/completions``。没有本地模型时不会报错中断，
调用方可以用 :meth:`LocalAI.available` 先探测。
"""

from __future__ import annotations

import json
import logging
import re

from .http import HttpClient

logger = logging.getLogger("javflow.local_ai")

DEFAULT_URL = "http://127.0.0.1:11434/v1/chat/completions"
DEFAULT_MODEL = "qwen2.5:7b"
_JSON_ARRAY = re.compile(r"\[.*\]", re.S)


class LocalAI:
    """最小可用的本地模型客户端。"""

    def __init__(
        self,
        client: HttpClient,
        *,
        url: str = "",
        model: str = "",
        timeout_note: str = "",
    ) -> None:
        self.client = client
        self.url = url or DEFAULT_URL
        self.model = model or DEFAULT_MODEL
        self._available: bool | None = None

    # ------------------------------------------------------------ 基础

    @property
    def models_url(self) -> str:
        return self.url.replace("/chat/completions", "/models")

    def available(self) -> bool:
        """探测本地服务是否在跑（``GET /v1/models``）。"""
        if self._available is not None:
            return self._available
        try:
            response = self.client.get(self.models_url)
            payload = response.json()
            self._available = bool(payload.get("data"))
        except Exception as exc:  # noqa: BLE001 - 没装/没启动都算不可用
            logger.info("本地 AI 不可用：%s", exc)
            self._available = False
        return self._available

    def chat(self, prompt: str, *, system: str = "", temperature: float = 0.2) -> str:
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        response = self.client.post_json(
            self.url,
            {"model": self.model, "messages": messages, "temperature": temperature},
        )
        payload = response.json()
        return payload["choices"][0]["message"]["content"].strip()

    # ------------------------------------------------------------ 翻译

    def translate(self, text: str, hints: list[tuple[str, str]] | None = None) -> str:
        prompt = "把下面的日文翻译成简体中文，只输出译文，不要解释。"
        if hints:
            prompt += "术语按这个译法：" + "、".join(f"{key}={value}" for key, value in hints) + "。"
        prompt += f"\n{text}"
        return self.chat(prompt)

    # ------------------------------------------------------------ 术语挖掘

    def mine_terms(self, samples: list[str], *, batch: int = 20, max_batches: int | None = None) -> dict[str, str]:
        """从标题/简介样本里提取特殊用语，返回 ``日文 -> 中文``。"""
        result: dict[str, str] = {}
        batches = [samples[i:i + batch] for i in range(0, len(samples), batch)]
        if max_batches:
            batches = batches[:max_batches]
        for index, chunk in enumerate(batches, start=1):
            joined = "\n".join(f"- {item}" for item in chunk if item)
            prompt = (
                "下面是一批日本成人影片的标题或简介。请提取其中的**特殊用语/俚语/行业黑话**"
                "（例如 中出し、パイズリ、痴女、寝取られ、素股 等），给出简体中文常用译法。\n"
                "只输出 JSON 数组，元素形如 {\"ja\": \"中出し\", \"zh\": \"中出\"}，"
                "不要解释、不要重复、最多 40 条。\n\n" + joined
            )
            try:
                answer = self.chat(prompt, system="你是日译中的术语专家，只输出 JSON。")
            except Exception as exc:  # noqa: BLE001 - 单批失败继续
                logger.warning("术语挖掘失败（第 %d 批）：%s", index, exc)
                continue
            result.update(_parse_pairs(answer))
            logger.info("术语挖掘：第 %d/%d 批，累计 %d 条", index, len(batches), len(result))
        return result


def _parse_pairs(answer: str) -> dict[str, str]:
    match = _JSON_ARRAY.search(answer or "")
    if not match:
        return {}
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return {}
    pairs: dict[str, str] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        ja = str(item.get("ja") or item.get("term") or "").strip()
        zh = str(item.get("zh") or item.get("translation") or "").strip()
        if ja and zh and len(ja) <= 20 and len(zh) <= 20:
            pairs[ja] = zh
    return pairs
