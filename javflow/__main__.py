"""``python -m javflow`` 入口（同时作为 PyInstaller 打包入口）。"""

from javflow.cli import entry

if __name__ == "__main__":
    entry()
