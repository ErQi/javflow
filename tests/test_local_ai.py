"""本地 AI 客户端测试（不打真实网络）。"""

from __future__ import annotations

import unittest

from javflow.local_ai import LocalAI, _parse_pairs


class FakeClient:
    def __init__(self, models: str = '{"data":[{"id":"qwen2.5:7b"}]}',
                 answer: str = "好的") -> None:
        self.models = models
        self.answer = answer
        self.calls: list[tuple] = []

    def get(self, url, *, params=None, headers=None):
        self.calls.append(("GET", url))
        return _Response(self.models)

    def post_json(self, url, payload, *, headers=None):
        self.calls.append(("POST", url, payload))
        return _Response('{"choices":[{"message":{"content":%s}}]}' % _json(self.answer))


class _Response:
    def __init__(self, text: str) -> None:
        self.text = text

    def json(self):
        import json
        return json.loads(self.text)


def _json(text: str) -> str:
    import json
    return json.dumps(text, ensure_ascii=False)


class LocalAITest(unittest.TestCase):
    def test_available(self) -> None:
        ai = LocalAI(FakeClient())
        self.assertTrue(ai.available())
        self.assertIn("/v1/models", FakeClient().models_url if False else ai.models_url)

    def test_unavailable(self) -> None:
        ai = LocalAI(FakeClient(models="{}"))
        self.assertFalse(ai.available())

    def test_translate_builds_prompt_with_hints(self) -> None:
        client = FakeClient(answer="译文")
        ai = LocalAI(client, url="http://127.0.0.1:11434/v1/chat/completions", model="m")
        result = ai.translate("中出し", [("中出し", "中出")])
        self.assertEqual(result, "译文")
        payload = client.calls[-1][2]
        self.assertIn("中出し=中出", payload["messages"][-1]["content"])

    def test_parse_pairs(self) -> None:
        answer = '结果如下：[{"ja":"中出し","zh":"中出"},{"ja":"パイズリ","zh":"乳交"}]'
        self.assertEqual(_parse_pairs(answer), {"中出し": "中出", "パイズリ": "乳交"})
        self.assertEqual(_parse_pairs("没有数组"), {})

    def test_mine_terms_merges_batches(self) -> None:
        client = FakeClient(answer='[{"ja":"痴女","zh":"痴女"}]')
        ai = LocalAI(client)
        result = ai.mine_terms(["a", "b"], batch=1)
        self.assertEqual(result, {"痴女": "痴女"})


if __name__ == "__main__":
    unittest.main()
