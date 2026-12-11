"""特殊用词词典测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from javflow.glossary import Glossary, strip_code


class GlossaryTest(unittest.TestCase):
    def test_post_fixes_only_when_source_has_term(self) -> None:
        glossary = Glossary()
        self.assertEqual(glossary.post("想要他妈的色情屁股影响者", "ヤリたいエロ尻インフルエンサー"),
                         "想干骚臀网红")
        # 原文没有该词时不动
        self.assertEqual(glossary.post("色情屁股", "関係ない文章"), "色情屁股")

    def test_post_fixes_nakadashi(self) -> None:
        glossary = Glossary()
        self.assertEqual(glossary.post("可以一起高潮的社团", "中出しできるサークル"), "可以中出的社团")

    def test_extra_terms_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "glossary.json"
            path.write_text('{"竿師": "男优"}', encoding="utf-8")
            glossary = Glossary.load(path)
            self.assertEqual(glossary.terms["竿師"], "男优")
            added = glossary.save_extra(path, {"竿師": "男优", "オナホ": "飞机杯", "新語": "新词"})
            self.assertEqual(added, 1)
            again = Glossary.load(path)
            self.assertEqual(again.terms["新語"], "新词")

    def test_strip_code(self) -> None:
        self.assertEqual(strip_code("ABF-399 想要"), "想要")
        self.assertEqual(strip_code("标题"), "标题")


if __name__ == "__main__":
    unittest.main()
