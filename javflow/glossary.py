"""特殊用词词典：日文 AV 术语 → 中文，以及机翻常见错误的纠正规则。

- ``TERMS`` 是内置词表：给本地/LLM 引擎当术语提示，也是 ``FIXES`` 的正确说法来源；
- ``FIXES`` / ``REGEX_FIXES`` 是译后纠正规则：只在**日文原文含该词**时，把译文里的错误说法换掉
  （把中文塞进日文原文再机翻会把整句拆坏，所以不在译前替换）；
- 用户/本地 AI 挖出来的词条写到 ``.cache/glossary.json``，启动时合并进内置词表。
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path

logger = logging.getLogger("javflow.glossary")

#: 内置词表：日文术语 → 中文（LLM 术语提示 / 译后纠正的正确说法）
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
    # 身份/称呼（机翻常译成“盒装小姐”“小姐姐”）
    "箱入りお嬢様": "千金大小姐",
    "箱入り娘": "千金小姐",
    "お嬢様": "大小姐",
    "実写版": "真人版",
    # 片商标签
    "本中専属": "本中专属",
    # 性处理
    "性処理": "性欲处理",
    # 气质/描写（Google 常把清楚译成“干净/整洁”、オホ声译成“大话”）
    "清楚": "清纯",
    "スケベ": "好色",
    "オホ声": "浪叫",
    "イキ潮": "潮吹",
    "イキまくり": "高潮连连",
    # 专有名词（机翻会音译成“四叶”“紫幽”“凯伦”）
    "紫陽": "紫阳",
    "かれん": "花恋",
}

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
    # 箱入り娘 / お嬢様：Google 会按字面译成“盒装女孩”“盒女”“盒装小姐”
    ("箱入りお嬢様", ("盒装小姐", "盒装大小姐", "盒装千金", "盒子小姐", "盒女"), "千金大小姐"),
    ("箱入り娘", ("盒装女孩", "盒装少女", "盒装小姐", "盒装娘", "盒女"), "千金小姐"),
    ("お嬢様", ("小姐姐",), "大小姐"),
    # 专有名词：紫陽（姓氏）被音译成“四叶”“紫幽”
    ("紫陽", ("四叶", "四葉", "紫幽"), "紫阳"),
    # 性欲処理残業させられる（被要求做性欲处理加班）：整句结构被拆坏
    (
        "性欲処理残業",
        ("逼加班应对性欲", "强迫加班应对性欲", "加班应对性欲",
         "逼加班性欲处理", "强迫加班性欲处理", "加班性欲处理"),
        "要求性欲处理加班",
    ),
    ("性処理", ("性治疗", "应对性欲", "应付性欲"), "性欲处理"),
    # 片商标签 本中専属 被译成“本州专属”
    ("本中専属", ("本州专属", "本州専属"), "本中专属"),
    # 清楚（清纯）被译成“干净”“整洁”；オホ声（浪叫）被译成“大话”
    ("清楚", ("整洁", "干净"), "清纯"),
    ("オホ声", ("大话",), "浪叫"),
    # 角色名 かれん 被音译成“凯伦”
    ("かれん", ("凯伦",), "花恋"),
]

#: 标题里出现就一定是机翻错误的说法（与原文无关）
ALWAYS_FIXES = [
    ("他妈的", "想干"),
    ("色情屁股", "骚臀"),
    ("影响者", "网红"),
]

#: 译后正则纠正：错误说法要看上下文才能认出（同样只在日文原文命中 term 时生效）
REGEX_FIXES: list[tuple[str, tuple[tuple[str, str], ...]]] = [
    # イキまくり（高潮连连）被译成「并射精」；只在“射精”紧跟标点时换，免得误伤男优描写
    ("イキまく", ((r"并射精(?=[！!。，,])", "并高潮连连"),)),
    # 箱入り娘 的“盒装”类推错译：兜住 FIXES 没列到的说法（盒装×× → 千金小姐）
    ("箱入り", ((r"盒装(?:女孩|少女|小姐|大小姐|千金|娘)", "千金小姐"),)),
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
        for term, rules in REGEX_FIXES:
            if term not in (source or ""):
                continue
            for pattern, right in rules:
                result = re.sub(pattern, right, result)
        return result


def strip_code(text: str) -> str:
    """去掉标题开头的番号，只留标题本体。"""
    return re.sub(r"^[A-Za-z0-9]+-\d+[A-Za-z]?\s+", "", (text or "").strip())
