"""头像盘点与本地索引的测试。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from javflow.emby import Person
from javflow.gfriends import GfriendsIndex
from javflow.inventory import build_inventory


def build_index(tmp: Path) -> GfriendsIndex:
    home = tmp / "gfriends"
    (home / "Avatar").mkdir(parents=True)
    (home / "image").mkdir()
    (home / "Getter").mkdir()
    tree = {
        "Information": {"TotalNum": 3},
        "Content": {
            "group": {
                "八掛うみ.jpg": "a.jpg?t=1",
                "AI-Fix-三上悠亜.jpg": "b.jpg?t=2",
                "別名.jpg": "c.jpg?t=3",
            }
        },
    }
    (home / "Getter" / "Filetree.json").write_text(
        json.dumps(tree, ensure_ascii=False), encoding="utf-8"
    )
    (home / "Avatar" / "本地演员.jpg").write_bytes(b"jpg")
    (home / "image" / "缓存演员.jpg").write_bytes(b"jpg")
    (home / "image" / "多头像-1.jpg").write_bytes(b"jpg")
    return GfriendsIndex(home)


class IndexTest(unittest.TestCase):
    def test_repo_names_normalized(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = build_index(Path(tmp))
            names = index.repo_names()

        self.assertIn("八掛うみ", names)
        self.assertIn("三上悠亜", names)
        self.assertNotIn("AI-Fix-三上悠亜", names)
        self.assertEqual(index.repo_count, 3)

    def test_local_and_cache_detection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = build_index(Path(tmp))
            self.assertTrue(index.has_local_avatar("本地演员"))
            self.assertFalse(index.has_local_avatar("缓存演员"))
            self.assertTrue(index.has_cached("缓存演员"))
            self.assertTrue(index.has_cached("多头像"))

    def test_repo_bracket_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = build_index(Path(tmp))
            self.assertTrue(index.repo_has("別名（旧）"))

    def test_missing_filetree_is_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = GfriendsIndex(Path(tmp))
            self.assertEqual(index.repo_names(), set())
            self.assertFalse(index.has_repo_tree)


class InventoryTest(unittest.TestCase):
    def test_statuses_and_counts(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = build_index(Path(tmp))
            actresses = {
                "八掛うみ": 3,
                "三上悠亜": 1,
                "本地演员": 2,
                "缓存演员": 1,
                "未匹配演员": 1,
                "无来源演员": 1,
            }
            persons = [
                Person(id="1", name="八掛うみ", has_image=True),
                Person(id="2", name="三上悠亜", has_image=False),
                Person(id="3", name="本地演员", has_image=False),
                Person(id="4", name="缓存演员", has_image=False),
                Person(id="5", name="无来源演员", has_image=False),
            ]
            inventory = build_inventory(actresses, persons, index)

        self.assertEqual(inventory.counts["imported"], 1)
        self.assertEqual(inventory.counts["local"], 1)
        self.assertEqual(inventory.counts["cached"], 1)
        self.assertEqual(inventory.counts["repo"], 1)
        self.assertEqual(inventory.counts["unmatched"], 1)
        self.assertEqual(inventory.counts["none"], 1)
        self.assertEqual(len(inventory.actionable), 3)
        self.assertEqual(len(inventory.missing), 1)
        self.assertEqual(inventory.entries[0].name, "八掛うみ")
        self.assertIn("已导入1", inventory.summary())

    def test_emby_unavailable_still_uses_local_sources(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            index = build_index(Path(tmp))
            inventory = build_inventory({"八掛うみ": 1, "无名演员": 1}, None, index)
        # 有仓库来源的照常归类，完全无来源的标为无来源（不误报“Emby 无此人”）
        self.assertEqual(inventory.counts["repo"], 1)
        self.assertEqual(inventory.counts["none"], 1)
        self.assertEqual(inventory.counts["unmatched"], 0)


if __name__ == "__main__":
    unittest.main()
