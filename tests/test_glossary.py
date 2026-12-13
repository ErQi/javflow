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

    def test_fix_boxed_ojou(self) -> None:
        """箱入りお嬢様（深闺大小姐）被按字面译成“盒装小姐”“盒女”。"""
        glossary = Glossary()
        source = "紫陽さんちの箱入りお嬢様に性欲処理残業させられる話 実写版"
        self.assertEqual(glossary.post("被四叶家的盒装小姐强迫加班应对性欲的故事", source),
                         "被紫阳家的千金大小姐要求性欲处理加班的故事")
        self.assertEqual(glossary.post("被紫幽家盒女逼加班应对性欲的故事", source),
                         "被紫阳家千金大小姐要求性欲处理加班的故事")

    def test_fix_proper_noun_gated_by_source(self) -> None:
        """紫陽 才纠正成“紫阳”；原文是四葉（人名）时不动。"""
        glossary = Glossary()
        self.assertEqual(glossary.post("被四叶家的小姐", "紫陽さんちの箱入り娘"), "被紫阳家的小姐")
        self.assertEqual(glossary.post("导师四叶老师", "四葉先生の話"), "导师四叶老师")

    def test_fix_clear_and_oho(self) -> None:
        glossary = Glossary()
        self.assertEqual(
            glossary.post("本州专属激情演绎整洁淫荡小姐姐，发出粗俗的大话并射精！",
                          "本中専属が清楚スケベなお嬢様を熱演！下品なオホ声漏らしてイキまくり！"),
            "本中专属激情演绎清纯淫荡大小姐，发出粗俗的浪叫并高潮连连！",
        )

    def test_regex_fix_keeps_male_ejaculation(self) -> None:
        """イキまく 的“并射精”要纠正；原文没这个词时不碰。"""
        glossary = Glossary()
        self.assertEqual(glossary.post("她颤抖并射精！", "デカ尻震わせイキまくり！"), "她颤抖并高潮连连！")
        self.assertEqual(glossary.post("他颤抖并射精！", "男が射精する"), "他颤抖并射精！")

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
