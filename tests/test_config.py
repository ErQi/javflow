"""配置加载与上游程序发现的测试。"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from javflow.config import (
    STEPS,
    ConfigError,
    library_dir_from_pattern,
    load_settings,
    parse_byte_size,
    patch_yaml_list,
    patch_yaml_scalar,
)

JAVSP_YML = """\
scanner:
  input_directory:  {input}
  filename_extensions: [.mp4, .mkv, .wmv]
  ignored_folder_name_pattern: ['^\\.', '^#recycle$']
  minimum_size: 232MiB
  skip_nfo_dir: yes
  manual: yes
summarizer:
  move_files: true
  path:
    output_folder_pattern: '{library}\\{{actress}}\\[{{num}}] {{title}}'
other:
  interactive: true
  check_update: true
  auto_update: true
"""

GFRIENDS_INI = """\
[媒体服务器]
Host_Url = http://127.0.0.1:8096/
Host_API = test-key

[下载设置]
Download_Path = ./image/

[导入设置]
Local_Path = ./Avatar/
OverWrite = 2
"""


def build_fixture(root: Path) -> tuple[Path, Path]:
    """构造与真实布局一致的最小目录树，返回 (项目目录, JavSP 配置路径)。"""
    javsp_dir = root / "JavSP-1.8.2-windows-x64"
    javsp_dir.mkdir(parents=True)
    (javsp_dir / "JavSP.exe").write_bytes(b"stub")
    input_dir = root / "待处理"
    library_dir = root / "小电影"
    input_dir.mkdir()
    library_dir.mkdir()
    config_path = javsp_dir / "config.yml"
    config_path.write_text(
        JAVSP_YML.format(input=str(input_dir), library=str(library_dir)), encoding="utf-8"
    )

    gfriends_dir = root / "Gfriends-Inputer-Windows-v3.04"
    gfriends_dir.mkdir()
    (gfriends_dir / "Gfriends Inputer.exe").write_bytes(b"stub")
    (gfriends_dir / "config.ini").write_text(GFRIENDS_INI, encoding="utf-8")

    project = root / "项目"
    project.mkdir()
    return project, config_path


class LoadSettingsTest(unittest.TestCase):
    def test_discovers_upstream_and_reads_dirs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, _ = build_fixture(root)
            settings = load_settings(base_dir=project)

            self.assertEqual(settings.javsp.input_dir, root / "待处理")
            self.assertEqual(settings.javsp.library_dir, root / "小电影")
            self.assertTrue(settings.javsp.move_files)
            self.assertEqual(settings.javsp.minimum_size, 232 * 1024**2)
            self.assertIn(".mp4", settings.javsp.extensions)
            self.assertTrue(settings.javsp.skip_nfo_dir)
            self.assertEqual(settings.steps, STEPS)
            self.assertEqual(settings.emby.host, "http://127.0.0.1:8096/")
            self.assertEqual(settings.emby.api_key, "test-key")

    def test_config_toml_overrides_paths(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, _ = build_fixture(root)
            other_input = root / "另一个待处理"
            other_input.mkdir()
            (project / "config.toml").write_text(
                "[paths]\n"
                'input_dir = "../另一个待处理"\n'
                "[emby]\n"
                'host = "http://127.0.0.1:9999/"\n'
                "[pipeline]\n"
                'steps = ["files", "avatars"]\n',
                encoding="utf-8",
            )
            settings = load_settings(base_dir=project)
            self.assertEqual(settings.javsp.input_dir, other_input)
            self.assertEqual(settings.emby.host, "http://127.0.0.1:9999/")
            self.assertEqual(settings.steps, ("files", "avatars"))

    def test_missing_javsp_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            empty = Path(tmp) / "空目录"
            empty.mkdir()
            with self.assertRaises(ConfigError):
                load_settings(base_dir=empty)

    def test_config_toml_in_parent_is_used(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, _ = build_fixture(root)
            distribution = project / "dist"
            distribution.mkdir()
            (project / "config.toml").write_text(
                '[emby]\nhost = "http://127.0.0.1:8888/"\n', encoding="utf-8"
            )
            settings = load_settings(base_dir=distribution)
            self.assertEqual(settings.emby.host, "http://127.0.0.1:8888/")

    def test_unknown_step_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, _ = build_fixture(root)
            with self.assertRaises(ConfigError):
                load_settings(base_dir=project, steps="files,nope")

    def test_empty_input_directory_raises(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            project, config_path = build_fixture(root)
            config_path.write_text(
                config_path.read_text(encoding="utf-8").replace(
                    f"input_directory:  {root / '待处理'}", "input_directory:"
                ),
                encoding="utf-8",
            )
            with self.assertRaises(ConfigError):
                load_settings(base_dir=project)


class YamlPatchTest(unittest.TestCase):
    def test_scalar_patch_keeps_other_lines(self) -> None:
        text = "scanner:\n  manual: yes\nother:\n  interactive: true\n"
        patched = patch_yaml_scalar(text, "manual", "no")
        self.assertIn("  manual: no", patched)
        self.assertIn("  interactive: true", patched)

    def test_scalar_patch_missing_key(self) -> None:
        with self.assertRaises(ConfigError):
            patch_yaml_scalar("scanner:\n  manual: yes\n", "auto_update", "false")

    def test_list_patch_appends_items(self) -> None:
        text = "scanner:\n  ignored_folder_name_pattern: ['^\\\\.', '^#recycle$']\n"
        patched = patch_yaml_list(text, "ignored_folder_name_pattern", ["^\\\\.", "^_javflow_stage$"])
        self.assertIn("^_javflow_stage$", patched)
        self.assertNotIn("^#recycle$", patched)


class HelpersTest(unittest.TestCase):
    def test_library_dir_from_pattern(self) -> None:
        pattern = r"G:\电影\小电影\{actress}\[{num}] {title}"
        self.assertEqual(library_dir_from_pattern(pattern), Path(r"G:\电影\小电影"))

    def test_library_dir_from_relative_pattern_raises(self) -> None:
        with self.assertRaises(ConfigError):
            library_dir_from_pattern("{actress}\\{title}")

    def test_parse_byte_size(self) -> None:
        self.assertEqual(parse_byte_size("232MiB"), 232 * 1024**2)
        self.assertEqual(parse_byte_size("1.5GB"), int(1.5 * 1000**3))
        with self.assertRaises(ConfigError):
            parse_byte_size("abc")


if __name__ == "__main__":
    unittest.main()
