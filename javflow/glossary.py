"""特殊用词词典：日文 AV 术语 → 中文，以及机翻常见错误的纠正规则。

- ``TERMS`` 是内置词表（译前替换用，命中就换成中文，避免机翻把术语翻歪）；
- ``FIXES`` 是译后纠正规则：只在**日文原文含该词**时，把译文里的错误说法换掉；
- 用户/本地 AI 挖出来的词条写到 ``.cache/glossary.json``，启动时合并进内置词表。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

logger = logging.getLogger("javflow.glossary")

#: 内置词表：日文术语 → 中文（译前替换）
TERMS: dict[str, str] = {
    # 标题/简介里最容易翻歪的
    "ヤリたい": "想干",
    "エロ尻": "骚臀",
    "エロいお尻": "骚臀",
    "インフルエンサー": "网红",
    "中出し": "中出",
    "パイズリ": "乳交",
    "パイズリ性交": "乳交",
    "フェラチオ": "口交",
    "フェラ": "口交",
    "手コキ": "打飞机",
    "素股": "素股",
    "ぶっかけ": "颜射",
    "顔射": "颜射",
    "口内射精": "口内射精",
    "ごっくん": "吞精",
    "精飲": "吞精",
    "潮吹き": "潮吹",
    "放尿": "放尿",
    "痴女": "痴女",
    "痴漢": "痴汉",
    "寝取られ": "被戴绿帽",
    "NTR": "NTR",
    "寝取り": "戴别人绿帽",
    "逆レイプ": "逆强奸",
    "レイプ": "强奸",
    "調教": "调教",
    "露出": "露出",
    "盗撮": "偷拍",
    "覗き": "偷窥",
    "催眠": "催眠",
    "媚薬": "春药",
    "催淫": "催情",
    "精力剤": "壮阳药",
    "早漏": "早泄",
    "絶倫": "绝伦",
    "肉便器": "肉便器",
    "童貞": "处男",
    "処女": "处女",
    "筆おろし": "开苞",
    "初体験": "初体验",
    "孕ませ": "弄怀孕",
    "妊娠": "怀孕",
    "中出し性交": "内射性交",
    # 人物/关系
    "人妻": "人妻",
    "義母": "继母",
    "義妹": "继妹",
    "義姉": "继姐",
    "義父": "继父",
    "義理の妹": "继妹",
    "義理の姉": "继姐",
    "妻": "妻子",
    "夫": "丈夫",
    "彼女": "女友",
    "彼氏": "男友",
    "元カノ": "前女友",
    "元カレ": "前男友",
    "浮気": "出轨",
    "不倫": "不伦",
    "二股": "脚踏两条船",
    "家庭教師": "家教",
    "ナース": "护士",
    "女子校生": "女高中生",
    "女子生徒": "女学生",
    "女教師": "女教师",
    "上司": "上司",
    "部下": "部下",
    "同僚": "同事",
    "後輩": "后辈",
    "先輩": "前辈",
    "幼馴染": "青梅竹马",
    "お姉さん": "姐姐",
    "お母さん": "母亲",
    "奥さん": "太太",
    "大家さん": "房东",
    "隣人": "邻居",
    # 场景
    "相部屋": "同房",
    "出張": "出差",
    "残業": "加班",
    "終電": "末班车",
    "温泉": "温泉",
    "密室": "密室",
    "図書館": "图书馆",
    "教室": "教室",
    "保健室": "保健室",
    "更衣室": "更衣室",
    "車内": "车内",
    "野外": "野外",
    "密室性交": "密室性交",
    # 身体/描写
    "巨乳": "巨乳",
    "爆乳": "爆乳",
    "美巨乳": "美巨乳",
    "美尻": "美臀",
    "美脚": "美腿",
    "スレンダー": "苗条",
    "むっちり": "丰满",
    "ぽっちゃり": "微胖",
    "ロリ": "萝莉",
    "熟女": "熟女",
    "美熟女": "美熟女",
    "制服": "制服",
    "水着": "泳装",
    "下着": "内裤",
    "パンチラ": "走光",
    "密着": "贴身",
    "濃厚": "浓厚",
    "汗だく": "满头大汗",
    "発情": "发情",
    "絶頂": "高潮",
    "寸止め": "寸止",
    "焦らし": "挑逗",
    "誘惑": "诱惑",
    "勃起": "勃起",
    "3P": "3P",
    "乱交": "乱交",
    "ハーレム": "后宫",
    "逆3P": "逆3P",
    "オナニー": "自慰",
    "チクニー": "乳头自慰",
    "オナホ": "飞机杯",
}

#: 不适合译前替换的词（动词/被动式，替换后反而丢语义，交给译后纠正）
PRE_EXCLUDE = {"ヤリたい", "寝取られ", "寝取り", "孕ませ", "レイプ", "逆レイプ"}

#: 译后纠正：日文原文含 term 时，把译文里的错误说法替换成正确说法
FIXES: list[tuple[str, tuple[str, ...], str]] = [
    ("中出し", ("一起高潮", "奶油馅", "内射性交"), "中出"),
    ("ヤリたい", ("他妈的", "想要他妈的"), "想干"),
    ("エロ尻", ("色情屁股", "色情臀部"), "骚臀"),
    ("インフルエンサー", ("影响者",), "网红"),
    ("パイズリ", ("派斯里", "奶炮", "奶交"), "乳交"),
    ("フェラ", ("费拉",), "口交"),
    ("チクニー", ("小鸡", "小弟弟"), "乳头自慰"),
    ("寝取られ", ("寝取",), "被戴绿帽"),
]

#: 标题里出现就一定是机翻错误的说法（与原文无关）
ALWAYS_FIXES = [
    ("他妈的", "想干"),
    ("色情屁股", "骚臀"),
    ("影响者", "网红"),
]

#: 不值得进词表的泛词（挖掘时过滤）
STOPWORDS = {"これ", "それ", "あれ", "です", "ます", "よう", "こと", "もの", "ため", "ところ"}


class Glossary:
    """内置词表 + 本地词表（``.cache/glossary.json``）。"""

    def __init__(self, extra: dict[str, str] | None = None) -> None:
        self.terms: dict[str, str] = dict(TERMS)
        if extra:
            self.terms.update({k: v for k, v in extra.items() if k and v})

    @classmethod
    def load(cls, path: Path | None = None) -> "Glossary":
        extra: dict[str, str] = {}
        if path is not None and path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    extra = {str(k): str(v) for k, v in data.items()}
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("读取本地词表失败：%s", exc)
        return cls(extra)

    def save_extra(self, path: Path, terms: dict[str, str]) -> int:
        """把新词条合并写回本地词表，返回新增条数。"""
        merged: dict[str, str] = {}
        if path.is_file():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    merged = {str(k): str(v) for k, v in data.items()}
            except (OSError, json.JSONDecodeError):
                merged = {}
        added = 0
        for key, value in terms.items():
            if not key or not value or key in TERMS:
                continue
            if merged.get(key) != value:
                merged[key] = value
                added += 1
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(merged, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        self.terms.update(merged)
        return added

    # ------------------------------------------------------------ 应用

    def pre(self, text: str) -> str:
        """译前把术语换成分好理解的中文，减少机翻跑偏。"""
        result = text or ""
        for key in sorted(self.terms, key=len, reverse=True):
            if key in PRE_EXCLUDE:
                continue
            if key in result:
                result = result.replace(key, self.terms[key])
        return result

    def clean(self, text: str) -> str:
        """标题级兜底：与原文无关的固定错译。"""
        result = text or ""
        for wrong, right in ALWAYS_FIXES:
            result = result.replace(wrong, right)
        return result

    def hints(self, source: str, limit: int = 8) -> list[tuple[str, str]]:
        """原文里出现的术语，给本地/LLM 翻译当提示。"""
        found = [(key, self.terms[key]) for key in self.terms if key in (source or "")]
        found.sort(key=lambda item: len(item[0]), reverse=True)
        return found[:limit]

    def post(self, translated: str, source: str) -> str:
        """译后纠正：只在原文确实含该日文词时替换。"""
        result = translated or ""
        for term, wrongs, right in FIXES:
            if term not in (source or ""):
                continue
            for wrong in sorted(wrongs, key=len, reverse=True):
                if wrong in result and right not in result:
                    result = result.replace(wrong, right)
        return result


def strip_code(text: str) -> str:
    """去掉标题开头的番号，只留标题本体。"""
    return re.sub(r"^[A-Za-z0-9]+-\d+[A-Za-z]?\s+", "", (text or "").strip())
