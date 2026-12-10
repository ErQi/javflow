"""头像仓库、本地优先与裁剪测试。"""

from __future__ import annotations

import io
import json
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from PIL import Image

from javflow.avatars import AvatarStore
from javflow.images import open_image


def jpeg_bytes(width: int, height: int) -> bytes:
    image = Image.new("RGB", (width, height), (200, 120, 80))
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    return buffer.getvalue()


class FakeClient:
    def __init__(self, payloads: dict[str, bytes]) -> None:
        self.payloads = payloads
        self.requested: list[str] = []

    def get_bytes(self, url: str) -> bytes:
        self.requested.append(url)
        return self.payloads[url]

    def get(self, url, *, params=None, headers=None):
        raise AssertionError("不应调用 get")


class AvatarStoreTest(unittest.TestCase):
    def build_store(self, root: Path) -> AvatarStore:
        (root / "Avatar").mkdir()
        (root / "cache").mkdir()
        store = AvatarStore(
            local_dir=root / "Avatar",
            cache_dir=root / "cache",
            repository="https://repo.test/base/",
        )
        tree = {
            "Content": {
                "group1": {
                    "演员甲.jpg": "演员甲.jpg?t=1",
                    "AI-Fix-演员乙.jpg": "AI-Fix-演员乙.jpg?t=2",
                }
            }
        }
        (root / "cache" / "Filetree.json").write_text(
            json.dumps(tree, ensure_ascii=False), encoding="utf-8"
        )
        return store

    def test_repo_url_and_ai_strip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = self.build_store(Path(tmp))
            url = store.repo_url("演员甲")
            self.assertTrue(url.startswith("https://repo.test/base/Content/group1/"))
            self.assertIn(urllib.parse.quote("演员甲.jpg"), url)
            url_ai = store.repo_url("演员乙")
            self.assertNotIn("AI-Fix-", url_ai)

    def test_local_priority(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self.build_store(root)
            (root / "Avatar" / "演员甲.jpg").write_bytes(jpeg_bytes(300, 300))
            client = FakeClient({})
            hit = store.ensure_avatar(client, "演员甲")
        self.assertEqual(hit.source, "local")
        self.assertEqual(client.requested, [])
        ratio = Image.open(io.BytesIO(hit.data)).size
        self.assertAlmostEqual(ratio[0] / ratio[1], 2 / 3, places=2)

    def test_repo_download_and_cache(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = self.build_store(root)
            url = store.repo_url("演员甲")
            client = FakeClient({url: jpeg_bytes(400, 600)})
            hit = store.ensure_avatar(client, "演员甲")
            self.assertEqual(hit.source, "repo")
            self.assertTrue(hit.path.exists())
            cached = store.cached_paths()
        self.assertIn("演员甲", cached)

    def test_missing_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = self.build_store(Path(tmp))
            self.assertIsNone(store.ensure_avatar(FakeClient({}), "不存在"))

    def test_image_ratio_helper(self) -> None:
        image = open_image(jpeg_bytes(400, 600))
        self.assertEqual(image.size, (400, 600))


if __name__ == "__main__":
    unittest.main()
