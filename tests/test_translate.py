"""翻译与语言判断测试。"""

from __future__ import annotations

import unittest

from javflow.translate import Translator, needs_translation
from support import json_response


class FakeClient:
    def __init__(self, payload: str) -> None:
        self.payload = payload
        self.calls: list[dict] = []

    def get(self, url, *, params=None, headers=None):
        self.calls.append({"url": url, "params": params})
        return json_response(self.payload)

    def post_json(self, url, payload, *, headers=None):
        self.calls.append({"url": url, "payload": payload})
        return json_response('{"choices":[{"message":{"content":"译文"}}]}')


class TranslateTest(unittest.TestCase):
    def test_google(self) -> None:
        client = FakeClient('[[["中文标题", "日本語", null, null]]]')
        translator = Translator(client, engine="google")
        self.assertEqual(translator.translate("日本語"), "中文标题")
        self.assertEqual(client.calls[0]["params"]["tl"], "zh-CN")

    def test_cache(self) -> None:
        client = FakeClient('[[["译文", "原文", null, null]]]')
        translator = Translator(client, engine="google")
        translator.translate("原文")
        translator.translate("原文")
        self.assertEqual(len(client.calls), 1)

    def test_none_engine(self) -> None:
        client = FakeClient("[]")
        translator = Translator(client, engine="none")
        self.assertEqual(translator.translate("日本語"), "日本語")
        self.assertEqual(client.calls, [])

    def test_openai(self) -> None:
        client = FakeClient("[]")
        translator = Translator(
            client, engine="openai", openai_url="https://api.test/chat", openai_api_key="k"
        )
        self.assertEqual(translator.translate("日本語"), "译文")

    def test_needs_translation(self) -> None:
        self.assertTrue(needs_translation("日本語のタイトル"))
        self.assertFalse(needs_translation("中文标题"))
        self.assertTrue(needs_translation("English title"))


if __name__ == "__main__":
    unittest.main()
