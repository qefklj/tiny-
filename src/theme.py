# -*- coding: utf-8 -*-
"""界面主题：调色板、命名字体、ttk 样式与经典控件换肤。

只依赖 tkinter，不 import 任何项目模块。换肤过程中的任何异常都被吞掉并记入
``last_error``，保证界面在 Win7 / Wine 等环境下不会因为主题能力缺失而崩溃。
"""
from typing import Any, Dict, List, Optional, Tuple

import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

PALETTES = {
    "light": {
        "window": "#F4F5F7", "panel": "#FFFFFF", "panel_alt": "#E6E8EC",
        "text": "#1D2129", "muted": "#4B5563", "border": "#D5D8DE",
        "input_bg": "#FFFFFF", "input_text": "#1D2129",
        "select_bg": "#2B6CB0", "select_text": "#FFFFFF",
        "primary": "#2B6CB0", "primary_text": "#FFFFFF",
        "danger": "#C53030", "danger_text": "#FFFFFF",
        "banner_idle": "#E6E8EC", "banner_busy": "#E8F0FE",
        "banner_error": "#FDECEA", "banner_done": "#E8F5E9",
        "progress_track": "#D5D8DE", "progress_fill": "#2B6CB0",
        "row_even": "#FFFFFF", "row_odd": "#F4F6F8",
        "row_long_delay": "#FFF3B0", "row_disabled_text": "#8A8F98",
        "canvas_bg": "#FFFFFF", "hit": "#3CB371", "miss": "#DC143C",
    },
    "dark": {
        "window": "#1E1F22", "panel": "#2A2C30", "panel_alt": "#32353A",
        "text": "#E6E6E6", "muted": "#9AA0A6", "border": "#3A3D42",
        "input_bg": "#1E1F22", "input_text": "#E6E6E6",
        "select_bg": "#4C8DF6", "select_text": "#FFFFFF",
        "primary": "#4C8DF6", "primary_text": "#FFFFFF",
        "danger": "#E5534B", "danger_text": "#FFFFFF",
        "banner_idle": "#2A2C30", "banner_busy": "#24344D",
        "banner_error": "#4A2A28", "banner_done": "#1F3A2A",
        "progress_track": "#3A3D42", "progress_fill": "#4C8DF6",
        "row_even": "#2A2C30", "row_odd": "#24262A",
        "row_long_delay": "#4A4324", "row_disabled_text": "#7A8088",
        "canvas_bg": "#2A2C30", "hit": "#3CB371", "miss": "#E5534B",
    },
}

DEFAULT_THEME = "light"
BASE_SIZE_PT = 10
MIN_SIZE_PT = 8
FONT_FAMILIES = ("Microsoft YaHei UI", "Microsoft YaHei", "SimSun")
TTK_THEME_CANDIDATES = ("clam", "alt", "default")
TREEVIEW_ROW_HEIGHT = 22
BANNER_STATES = ("idle", "busy", "error", "done")

# 命名字体：(名称, 相对字号, 字重)；TkFixedFont 只改字号以保持代码块等宽
_NAMED_FONT_SPECS = (
    ("TkDefaultFont", 0, "normal"),
    ("TkTextFont", 0, "normal"),
    ("TkFixedFont", 0, "normal"),
    ("TinyBody", 0, "normal"),
    ("TinyBold", 0, "bold"),
    ("TinySmall", -1, "normal"),
    ("TinyTitle", 2, "bold"),
)

# 最近一次 apply_theme / set_font_scale 内部异常文本；无异常时为 None
last_error: Optional[str] = None

_active_ttk_theme = ""
_tracked: List[Tuple[Any, str]] = []


def palette(name: str) -> Dict[str, str]:
    """返回主题调色板副本；未知主题名回退到 light。"""
    return dict(PALETTES.get(str(name), PALETTES[DEFAULT_THEME]))


def scaled_size(font_scale: float) -> int:
    """按字号缩放换算基准字号（最小 8 磅）。"""
    try:
        scale = float(font_scale)
    except (TypeError, ValueError):
        scale = 1.0
    if not scale > 0:
        scale = 1.0
    return max(MIN_SIZE_PT, int(round(BASE_SIZE_PT * scale)))


def row_height(font_scale: float) -> int:
    """Treeview 行高随字号缩放。"""
    try:
        scale = float(font_scale)
    except (TypeError, ValueError):
        scale = 1.0
    if not scale > 0:
        scale = 1.0
    return int(round(TREEVIEW_ROW_HEIGHT * scale))


def banner_styles(state: str) -> Dict[str, str]:
    """横幅在指定状态（idle / busy / error / done）下各控件应使用的样式名。"""
    key = str(state).lower()
    if key not in BANNER_STATES:
        key = "idle"
    prefix = "Banner%s" % key.capitalize()
    return {
        "frame": "%s.TFrame" % prefix,
        "title": "%s.Title.TLabel" % prefix,
        "text": "%s.Text.TLabel" % prefix,
        "small": "%s.Small.TLabel" % prefix,
    }


def current_ttk_theme() -> str:
    """实际启用的 ttk 主题名（clam / alt / default 之一）。"""
    return _active_ttk_theme


def track(widget, role: str = "body") -> None:
    """登记需要换肤的经典控件（Listbox / Text / Canvas / Menu 等）。"""
    for entry in _tracked:
        if entry[0] is widget:
            return
    _tracked.append((widget, str(role)))


def untrack(widget) -> None:
    """取消登记；控件销毁前调用可避免长期持有引用。"""
    for index in range(len(_tracked) - 1, -1, -1):
        if _tracked[index][0] is widget:
            del _tracked[index]


def apply_theme(root, name: str, font_scale: float = 1.0) -> None:
    """设置 ttk 主题 + 命名字体 + 样式 + 已登记经典控件配色。"""
    global last_error
    last_error = None
    try:
        colors = palette(name)
        style = ttk.Style(root)
        _use_ttk_theme(style)
        _configure_fonts(root, font_scale)
        _configure_styles(style, colors, font_scale)
        _apply_classic_widgets(colors)
        root.configure(background=colors["window"])
    except Exception as exc:  # 换肤失败保持原外观，不影响功能
        last_error = str(exc) or exc.__class__.__name__


def set_font_scale(root, font_scale: float = 1.0) -> None:
    """只重配命名字体与 Treeview 行高。"""
    global last_error
    try:
        _configure_fonts(root, font_scale)
        style = ttk.Style(root)
        style.configure("Treeview", rowheight=row_height(font_scale))
    except Exception as exc:
        last_error = str(exc) or exc.__class__.__name__


# ---------- 内部实现 ----------
def _use_ttk_theme(style) -> None:
    global _active_ttk_theme, last_error
    for candidate in TTK_THEME_CANDIDATES:
        try:
            style.theme_use(candidate)
            _active_ttk_theme = candidate
            return
        except Exception:
            continue
    # 全部候选都不可用时沿用当前主题，界面退回系统默认外观
    _active_ttk_theme = str(style.theme_use())
    last_error = "ttk 主题不可用：%s" % "/".join(TTK_THEME_CANDIDATES)


def _resolve_family(root) -> str:
    try:
        families = set(tkfont.families(root))
    except Exception:
        families = set()
    for candidate in FONT_FAMILIES:
        if candidate in families:
            return candidate
    try:
        return str(root.tk.call("font", "actual", "TkDefaultFont", "-family"))
    except Exception:
        return ""


def _configure_named_font(root, name: str, family: str, size: int, weight: str) -> None:
    # 直接用 Tcl 命令操作命名字体，避免 Python 侧 Font 对象被回收时删除命名字体
    options: List[Any] = ["-size", size, "-weight", weight]
    if family:
        options.extend(["-family", family])
    try:
        root.tk.call("font", "configure", name, *options)
    except tk.TclError:
        root.tk.call("font", "create", name, *options)


def _configure_fonts(root, font_scale: float) -> None:
    base = scaled_size(font_scale)
    family = _resolve_family(root)
    for name, relative, weight in _NAMED_FONT_SPECS:
        size = max(MIN_SIZE_PT, base + relative)
        if name == "TkFixedFont":
            _configure_named_font(root, name, "", size, weight)
        else:
            _configure_named_font(root, name, family, size, weight)


def _configure_styles(style, colors: Dict[str, str], font_scale: float) -> None:
    style.configure(".", background=colors["window"], foreground=colors["text"])
    style.configure("TFrame", background=colors["window"])
    style.configure("TLabel", background=colors["window"], foreground=colors["text"])
    style.configure("Panel.TFrame", background=colors["panel"])
    style.configure("Panel.TLabel", background=colors["panel"], foreground=colors["text"])
    style.configure(
        "Muted.TLabel",
        background=colors["window"],
        foreground=colors["muted"],
        font="TinySmall",
    )
    style.configure(
        "PanelMuted.TLabel",
        background=colors["panel"],
        foreground=colors["muted"],
        font="TinySmall",
    )

    _configure_banner_styles(style, colors)

    style.configure(
        "TButton",
        background=colors["panel"],
        foreground=colors["text"],
        bordercolor=colors["border"],
        focusthickness=1,
        padding=(10, 4),
    )
    style.map(
        "TButton",
        background=[
            ("disabled", colors["panel"]),
            ("pressed", colors["select_bg"]),
            ("hover", colors["panel_alt"]),
        ],
        foreground=[
            ("disabled", colors["muted"]),
            ("pressed", colors["select_text"]),
        ],
    )
    style.configure(
        "Primary.TButton",
        background=colors["primary"],
        foreground=colors["primary_text"],
        bordercolor=colors["border"],
        focusthickness=1,
        padding=(10, 4),
        font="TinyBold",
    )
    style.map(
        "Primary.TButton",
        background=[
            ("disabled", colors["panel_alt"]),
            ("pressed", colors["select_bg"]),
            ("hover", colors["primary"]),
        ],
        foreground=[
            ("disabled", colors["muted"]),
            ("pressed", colors["select_text"]),
        ],
    )
    style.configure(
        "Danger.TButton",
        background=colors["danger"],
        foreground=colors["danger_text"],
        bordercolor=colors["border"],
        focusthickness=1,
        padding=(10, 4),
        font="TinyBold",
    )
    style.map(
        "Danger.TButton",
        background=[
            ("disabled", colors["panel_alt"]),
            ("pressed", colors["select_bg"]),
            ("hover", colors["danger"]),
        ],
        foreground=[
            ("disabled", colors["muted"]),
            ("pressed", colors["select_text"]),
        ],
    )
    style.configure(
        "Quiet.TButton",
        background=colors["panel"],
        foreground=colors["text"],
        bordercolor=colors["border"],
        focusthickness=1,
        padding=(6, 2),
    )
    style.map(
        "Quiet.TButton",
        background=[
            ("disabled", colors["panel"]),
            ("pressed", colors["select_bg"]),
            ("hover", colors["panel_alt"]),
        ],
        foreground=[
            ("disabled", colors["muted"]),
            ("pressed", colors["select_text"]),
        ],
    )

    style.configure(
        "TEntry",
        fieldbackground=colors["input_bg"],
        foreground=colors["input_text"],
        bordercolor=colors["border"],
        insertcolor=colors["text"],
    )
    style.configure(
        "TCombobox",
        fieldbackground=colors["input_bg"],
        foreground=colors["input_text"],
        bordercolor=colors["border"],
        insertcolor=colors["text"],
        arrowcolor=colors["muted"],
        background=colors["panel"],
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", colors["panel"])],
        foreground=[("readonly", colors["text"])],
        arrowcolor=[("disabled", colors["muted"])],
    )
    style.configure(
        "TCheckbutton",
        background=colors["panel"],
        foreground=colors["text"],
        indicatorcolor=colors["input_bg"],
    )
    style.map("TCheckbutton", foreground=[("disabled", colors["muted"])])

    style.configure(
        "TProgressbar",
        troughcolor=colors["progress_track"],
        background=colors["progress_fill"],
        bordercolor=colors["border"],
    )
    style.configure(
        "Horizontal.TProgressbar",
        troughcolor=colors["progress_track"],
        background=colors["progress_fill"],
        bordercolor=colors["border"],
    )

    style.configure(
        "Treeview",
        background=colors["row_even"],
        fieldbackground=colors["row_even"],
        foreground=colors["text"],
        bordercolor=colors["border"],
        rowheight=row_height(font_scale),
        font="TinyBody",
    )
    style.map(
        "Treeview",
        background=[("selected", colors["select_bg"])],
        foreground=[("selected", colors["select_text"])],
    )
    style.configure(
        "Treeview.Heading",
        background=colors["panel_alt"],
        foreground=colors["muted"],
        font="TinyBold",
    )

    style.configure(
        "TLabelframe", background=colors["panel"], bordercolor=colors["border"]
    )
    style.configure(
        "TLabelframe.Label", background=colors["panel"], foreground=colors["text"]
    )


def _configure_banner_styles(style, colors: Dict[str, str]) -> None:
    for state in BANNER_STATES:
        background = colors["banner_" + state]
        prefix = "Banner%s" % state.capitalize()
        style.configure("%s.TFrame" % prefix, background=background)
        style.configure(
            "%s.Title.TLabel" % prefix,
            background=background,
            foreground=colors["text"],
            font="TinyTitle",
        )
        style.configure(
            "%s.Text.TLabel" % prefix,
            background=background,
            foreground=colors["text"],
            font="TinyBody",
        )
        style.configure(
            "%s.Small.TLabel" % prefix,
            background=background,
            foreground=colors["muted"],
            font="TinySmall",
        )


def _apply_classic_widgets(colors: Dict[str, str]) -> None:
    for entry in list(_tracked):
        widget, role = entry
        try:
            _configure_classic(widget, role, colors)
        except Exception:
            # 控件已销毁或不支持该选项：直接注销，避免长期持有失效引用
            _forget(entry)


def _forget(entry: Tuple[Any, str]) -> None:
    for index in range(len(_tracked) - 1, -1, -1):
        if _tracked[index] is entry:
            del _tracked[index]
            return


def _configure_classic(widget, role: str, colors: Dict[str, str]) -> None:
    widget_class = widget.winfo_class()
    if widget_class == "Listbox":
        widget.configure(
            background=colors["row_even"],
            foreground=colors["text"],
            selectbackground=colors["select_bg"],
            selectforeground=colors["select_text"],
            highlightbackground=colors["border"],
        )
    elif widget_class == "Text":
        widget.configure(
            background=colors["row_even"],
            foreground=colors["text"],
            selectbackground=colors["select_bg"],
            selectforeground=colors["select_text"],
            highlightbackground=colors["border"],
            insertbackground=colors["text"],
        )
    elif widget_class == "Canvas":
        widget.configure(background=colors["canvas_bg"])
    elif widget_class == "Menu":
        widget.configure(
            background=colors["panel"],
            foreground=colors["text"],
            activebackground=colors["select_bg"],
            activeforeground=colors["select_text"],
        )
    elif role == "input":
        widget.configure(
            background=colors["input_bg"],
            foreground=colors["input_text"],
            insertbackground=colors["text"],
            highlightbackground=colors["border"],
        )
