"""头像盘点分类测试。"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from javflow.avatars import AvatarStore
from javflow.emby import Person
from javflow.inventory import build_inventory


def make_store(root: Path) -> AvatarStore:
    (root / "Avatar").mkdir()
    (root / "cache").mkdir()
    store = AvatarStore(local_dir=root / "Avatar", cache_dir=root / "cache", repository="https://r.test/")
    tree = {"Content": {"g": {"仓库演员.jpg": "a.jpg?t=1"}}}
    (root / "cache" / "Filetree.json").write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
    return store


class InventoryTest(unittest.TestCase):
    def test_statuses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = make_store(root)
            (root / "Avatar" / "本地演员.jpg").write_bytes(b"jpg")
            (root / "cache" / "缓存演员.jpg").write_bytes(b"jpg")
            actresses = {
                "已导入演员": 2,
                "本地演员": 1,
                "缓存演员": 1,
                "仓库演员": 1,
                "无来源演员": 1,
                "无此人演员": 1,
            }
            persons = [
                Person("1", "已导入演员", True),
                Person("2", "本地演员", False),
                Person("3", "缓存演员", False),
                Person("4", "仓库演员", False),
                Person("5", "无来源演员", False),
            ]
            inventory = build_inventory(actresses, persons, store)

        self.assertEqual(inventory.counts["imported"], 1)
        self.assertEqual(inventory.counts["local"], 1)
        self.assertEqual(inventory.counts["cached"], 1)
        self.assertEqual(inventory.counts["repo"], 1)
        self.assertEqual(inventory.counts["none"], 1)
        self.assertEqual(inventory.counts["unmatched"], 1)
        self.assertEqual(len(inventory.actionable), 3)
        self.assertIn("已导入1", inventory.summary())

    def test_emby_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            inventory = build_inventory({"仓库演员": 1, "未知演员": 1}, None, store)
        self.assertEqual(inventory.counts["repo"], 1)
        self.assertEqual(inventory.counts["none"], 1)
        self.assertEqual(inventory.counts["unmatched"], 0)


if __name__ == "__main__":
    unittest.main()
