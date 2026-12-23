# -*- coding: utf-8 -*-
"""内置使用说明书：定位文件、读取文本与轻量 Markdown 分块。"""
import os
import sys
from typing import List, Tuple

# 开发时直接读取 docs/ 下的说明书草稿（兼容项目根目录旧位置）；打包后读取随 exe 一起打入的 manual.md
SOURCE_MANUAL_NAME = "宏工具使用说明书-草稿.md"
FROZEN_MANUAL_NAME = "manual.md"


class HelpContentError(RuntimeError):
    """读取使用说明书失败。"""


def manual_path() -> str:
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", None)
        if not base:
            base = os.path.dirname(os.path.abspath(sys.executable))
        return os.path.join(base, FROZEN_MANUAL_NAME)
    src_dir = os.path.dirname(os.path.abspath(__file__))
    project_root = os.path.dirname(src_dir)
    docs_path = os.path.join(project_root, "docs", SOURCE_MANUAL_NAME)
    if os.path.isfile(docs_path):
        return docs_path
    return os.path.join(project_root, SOURCE_MANUAL_NAME)


def load_manual_text() -> str:
    path = manual_path()
    try:
        with open(path, "r", encoding="utf-8-sig") as handle:
            return handle.read()
    except OSError as exc:
        raise HelpContentError("无法读取使用说明文件（%s）：%s" % (path, exc))
    except UnicodeError as exc:
        raise HelpContentError("使用说明文件编码错误（%s）：%s" % (path, exc))


def _strip_bold(text: str) -> str:
    return text.replace("**", "")


def parse_manual_blocks(markdown_text: str) -> List[Tuple[str, str]]:
    """把说明书的轻量 Markdown 拆成 (kind, text) 块，供帮助窗口排版。"""
    blocks = []  # type: List[Tuple[str, str]]
    in_code = False
    for raw_line in markdown_text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            blocks.append(("code", raw_line))
            continue
        if stripped.startswith("### "):
            blocks.append(("h3", _strip_bold(stripped[4:].strip())))
        elif stripped.startswith("## "):
            blocks.append(("h2", _strip_bold(stripped[3:].strip())))
        elif stripped.startswith("# "):
            blocks.append(("h1", _strip_bold(stripped[2:].strip())))
        else:
            blocks.append(("text", _strip_bold(raw_line)))
    return blocks
