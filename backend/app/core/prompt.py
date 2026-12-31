"""提示词文件的读取。"""

from pathlib import Path


def load_prompt(path: str | Path) -> str:
    """按 UTF-8 读取提示词文件。"""
    return Path(path).read_text(encoding="utf-8")
