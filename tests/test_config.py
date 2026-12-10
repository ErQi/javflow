"""配置加载测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from javflow.config import ConfigError, load_settings


class ConfigTest(unittest.TestCase):
    def write_config(self, root: Path, extra: str = "") -> Path:
        input_dir = root / "待处理"
        input_dir.mkdir(exist_ok=True)
        config = root / "config.toml"
        config.write_text(
            "[paths]\n"
            f"input_dir = '{input_dir}'\n"
            f"library_dir = '{root / '小电影'}'\n"
            "[network]\nproxy = 'http://127.0.0.1:7890'\ninterval = 0.5\n"
            "[scraper]\nsites = ['javdb']\nmin_size_mb = 50\n"
            "[translate]\nengine = 'google'\n"
            "[emby]\nhost = 'http://127.0.0.1:8096/'\napi_key = 'k'\n"
            + extra,
            encoding="utf-8",
        )
        return config

    def test_load_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_config(root)
            settings = load_settings(base_dir=root)
        self.assertEqual(settings.scraper.sites, ("javdb",))
        self.assertEqual(settings.scraper.min_size_bytes, 50 * 1024 * 1024)
        self.assertEqual(settings.network.proxy, "http://127.0.0.1:7890")
        self.assertEqual(settings.organize.folder_pattern, "{actress}\\[{num}] {title}")
        self.assertEqual(settings.steps, ("files", "scrape", "refresh", "avatars"))

    def test_steps_override(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_config(root)
            settings = load_settings(base_dir=root, steps="files,scrape")
        self.assertEqual(settings.steps, ("files", "scrape"))

    def test_unknown_step(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.write_config(root)
            with self.assertRaises(ConfigError):
                load_settings(base_dir=root, steps="files,nope")

    def test_missing_input_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self.write_config(root)
            config.write_text(
                config.read_text(encoding="utf-8").replace("input_dir = ", "input_dirX = "),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_settings(base_dir=root)

    def test_missing_config_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ConfigError):
                load_settings(base_dir=Path(tmp))

    def test_emby_required_for_avatar_stage(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = self.write_config(root)
            config.write_text(
                config.read_text(encoding="utf-8").replace("api_key = 'k'", "api_key = ''"),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_settings(base_dir=root, steps="avatars")


if __name__ == "__main__":
    unittest.main()
