"""用本地 AI 分析库里的日文标题/简介，挖掘特殊用语，扩充内置词典。

前提：本机跑着 OpenAI 兼容的本地模型（默认 Ollama：http://127.0.0.1:11434/v1）。

    ollama serve
    ollama pull qwen2.5:7b

用法：
    python tools/mine_glossary.py                 # 用默认地址/模型
    python tools/mine_glossary.py --limit 100     # 只分析 100 条样本
    python tools/mine_glossary.py --url http://127.0.0.1:1234/v1/chat/completions --model qwen2.5-7b
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from javflow.config import load_settings  # noqa: E402
from javflow.glossary import Glossary  # noqa: E402
from javflow.http import HttpClient  # noqa: E402
from javflow.local_ai import LocalAI  # noqa: E402

CACHE = Path(r"G:\电影\jav\.cache\jav321")
GLOSSARY = Path(r"G:\电影\jav\.cache\glossary.json")


def samples(limit: int | None) -> list[str]:
    texts: list[str] = []
    for path in sorted(CACHE.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not data.get("found"):
            continue
        for key in ("title", "plot"):
            value = (data.get(key) or "").strip()
            if value:
                texts.append(value)
        if limit and len(texts) >= limit:
            break
    return texts[:limit] if limit else texts


def main() -> int:
    settings = load_settings()
    url = ""
    model = ""
    for index, arg in enumerate(sys.argv):
        if arg == "--url" and index + 1 < len(sys.argv):
            url = sys.argv[index + 1]
        if arg == "--model" and index + 1 < len(sys.argv):
            model = sys.argv[index + 1]
    limit = None
    if "--limit" in sys.argv:
        limit = int(sys.argv[sys.argv.index("--limit") + 1])

    client = HttpClient(proxy=settings.network.proxy or None, timeout=120, retries=1, interval=0)
    ai = LocalAI(client, url=url or settings.translate.local_url, model=model or settings.translate.local_model)
    if not ai.available():
        print(f"× 本地 AI 没有响应：{ai.models_url}")
        print("  先启动本地模型（Ollama: `ollama serve` + `ollama pull qwen2.5:7b`），")
        print("  或在 config.toml 里配置 translate.local_url / translate.local_model。")
        return 2

    texts = samples(limit)
    print(f"样本 {len(texts)} 条，模型 {ai.model}", flush=True)
    found = ai.mine_terms(texts)
    glossary = Glossary.load(GLOSSARY)
    added = glossary.save_extra(GLOSSARY, found)
    print(f"挖掘到 {len(found)} 条，新增 {added} 条 -> {GLOSSARY}")
    for key, value in list(found.items())[:20]:
        print(f"  {key} -> {value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
