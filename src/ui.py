# -*- coding: utf-8 -*-
"""宏工具界面：主窗口、编辑窗口与区域拾取。"""
import copy
import math
import os
import queue
import re
import threading
import time
import tkinter as tk
import tkinter.filedialog as filedialog
import tkinter.messagebox as messagebox
from tkinter import ttk

import appmeta
import display
import estop
import help_content
import model
import player
import recorder as recorder_module
import theme
import vision
import winapi

# 测试通过 patch("ui.Recorder") 注入假录制器，因此保留模块级名字
Recorder = recorder_module.Recorder
RecorderError = recorder_module.RecorderError

HK_RECORD = 1
HK_PLAY = 2
HK_WAIT_AT_CURSOR = 3

POLL_INTERVAL_MS = 50
COUNTDOWN_TICK_MS = 100

_INT_RE = re.compile(r"^[+-]?\d+$")
_NUMBER_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d*)?|\.\d+)$")
_GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)(?:([+-]\d+)([+-]\d+))?$")
_LONG_DELAY_MS = 1000

DEFAULT_WINDOW_GEOMETRY = "640x380"
MIN_WINDOW_WIDTH = 560
MIN_WINDOW_HEIGHT = 340

EDITOR_DEFAULT_WIDTH = 900
EDITOR_DEFAULT_HEIGHT = 600
EDITOR_WINDOW_GEOMETRY = "%dx%d" % (EDITOR_DEFAULT_WIDTH, EDITOR_DEFAULT_HEIGHT)
EDITOR_MIN_WIDTH = 760
EDITOR_MIN_HEIGHT = 520
EDITOR_PANE_PADDING = 8
EDITOR_FORM_LABEL_MIN_WIDTH = 140

# 编辑窗口步骤列表列：(列 id, 标题, 宽度, 最小宽度, 是否拉伸, 对齐)
EDITOR_COLUMNS = (
    ("index", "序号", 52, 52, False, "center"),
    ("type", "类型", 76, 76, False, "w"),
    ("summary", "摘要", 300, 220, True, "w"),
    ("delay", "延时", 68, 68, False, "e"),
    ("enabled", "启用", 52, 52, False, "center"),
)

# 状态徽标文字 → 横幅底色状态（未知徽标按"就绪"处理）
_STATE_BANNER = {
    "就绪": "idle",
    "录制中": "busy",
    "即将回放": "busy",
    "回放中": "busy",
    "正在停止": "idle",
    "已完成": "done",
    "失败": "error",
}

FONT_SCALE_LABELS = (("1.0", "100%"), ("1.25", "125%"), ("1.5", "150%"))


def _font_scale_label(scale):
    """字号缩放值 → 下拉框显示文案。"""
    for value, label in FONT_SCALE_LABELS:
        if abs(float(value) - float(scale)) < 1e-9:
            return label
    return "100%"


def _font_scale_from_label(label):
    """下拉框显示文案 → 字号缩放值；未知文案回退 1.0。"""
    for value, text in FONT_SCALE_LABELS:
        if text == str(label).strip():
            return float(value)
    return 1.0


def _content_fitted_size(window, width, height):
    """返回不小于内容所需、且不超过屏幕的 (宽, 高)。"""
    try:
        window.update_idletasks()
        width = max(int(width), int(window.winfo_reqwidth()))
        height = max(int(height), int(window.winfo_reqheight()))
    except Exception:
        return int(width), int(height)
    try:
        screen_width, screen_height = winapi.get_screen_size()
        width = min(width, int(screen_width))
        height = min(height, int(screen_height))
    except Exception:
        pass
    return width, height


def _clamped_position(x, y, width, height):
    """窗口放大后若超出屏幕，向屏幕内平移。"""
    try:
        screen_width, screen_height = winapi.get_screen_size()
    except Exception:
        return int(x), int(y)
    x = max(0, min(int(x), int(screen_width) - int(width)))
    y = max(0, min(int(y), int(screen_height) - int(height)))
    return x, y


class MacroApp:
    def __init__(self, root=None, config_path=None, log_path=None, start_hotkeys=True):
        self.root = root if root is not None else tk.Tk()
        self._config_path = config_path
        self.log_path = log_path
        if config_path is None:
            self.config = model.ensure_config()
        else:
            self.config = model.load_config(config_path)

        self.flow = None
        self.flow_path = None
        self.recording = False
        self.playing = False
        self.recorder = None
        self.stop_event = None
        self.player_thread = None
        self.editor = None
        self.help_window = None
        self.hotkeys = None

        self._queue = queue.Queue()
        self._closed = False
        self._poll_job = None
        self._last_record_count = 0
        self._last_record_error = None
        self._parsed_settings = None

        self.esc_watcher = None
        self._esc_stopped = False
        self._esc_available = model.safety_settings(self.config)["enabled"]
        self._esc_error = None
        self._counting_down = False
        self._countdown_job = None
        self._countdown_remaining_ms = 0
        self._pending_playback = None
        self._last_step_index = -1
        self._current_loop = 1
        self._playback_total_steps = 0
        self._playback_loops = 1
        self._status_wraplength = 0
        self._theme_name = model.ui_theme(self.config)
        self._font_scale = model.ui_font_scale(self.config)

        self.status_var = tk.StringVar(master=self.root, value="就绪")
        self.state_var = tk.StringVar(master=self.root, value="就绪")
        self.progress_var = tk.StringVar(master=self.root, value="")
        self.hint_var = tk.StringVar(master=self.root, value="")
        self.speed_var = tk.StringVar(master=self.root, value="1.0")
        self.loops_var = tk.StringVar(master=self.root, value="1")
        self.interval_var = tk.StringVar(master=self.root, value="0")
        self.file_info_var = tk.StringVar(master=self.root, value="")
        self.topmost_var = tk.BooleanVar(
            master=self.root, value=model.ui_always_on_top(self.config)
        )
        self.font_scale_var = tk.StringVar(
            master=self.root, value=_font_scale_label(self._font_scale)
        )

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._update_file_info()

        # 变量回调必须在控件建好之后挂上，避免构造期间触发保存
        self.topmost_var.trace_add("write", self._on_topmost_changed)
        self.font_scale_var.trace_add("write", self._on_font_scale_changed)

        if start_hotkeys:
            self._start_hotkeys()

        try:
            self._poll_job = self.root.after(POLL_INTERVAL_MS, self._poll_queue)
        except Exception:
            self._poll_job = None

    # ---------- 界面搭建 ----------
    def _build_ui(self):
        self.root.title(appmeta.window_title())
        try:
            self.root.minsize(MIN_WINDOW_WIDTH, MIN_WINDOW_HEIGHT)
        except Exception:
            pass
        theme.apply_theme(self.root, self._theme_name, self._font_scale)

        self.banner_frame = ttk.Frame(self.root, padding=(12, 8))
        self.banner_frame.pack(fill="x")
        self.banner_frame.grid_columnconfigure(1, weight=1)
        self.state_label = ttk.Label(self.banner_frame, textvariable=self.state_var)
        self.state_label.grid(row=0, column=0, sticky="w", padx=(0, 12))
        self.status_label = ttk.Label(
            self.banner_frame, textvariable=self.status_var, anchor="w", justify="left"
        )
        self.status_label.grid(row=0, column=1, sticky="we")
        self.progress_label = ttk.Label(
            self.banner_frame, textvariable=self.progress_var, anchor="w"
        )
        self.progress_label.grid(row=1, column=0, sticky="w", padx=(0, 12), pady=(4, 0))
        self.progress_bar = ttk.Progressbar(
            self.banner_frame, orient="horizontal", mode="determinate", maximum=1, value=0
        )
        self.progress_bar.grid(row=1, column=1, sticky="we", pady=(6, 0))
        self.banner_frame.bind("<Configure>", self._on_banner_configure)

        body = ttk.Frame(self.root, padding=(12, 10))
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        left = ttk.Frame(body, style="Panel.TFrame", padding=10)
        left.grid(row=0, column=0, sticky="ns", padx=(0, 10))
        self.record_button = ttk.Button(
            left,
            text="录制",
            width=12,
            style="Primary.TButton",
            command=self._on_record_button,
        )
        self.record_button.pack(fill="x", pady=(0, 6))
        self.play_button = ttk.Button(
            left,
            text="回放",
            width=12,
            style="Primary.TButton",
            command=self._on_play_button,
        )
        self.play_button.pack(fill="x", pady=(0, 6))
        self.topmost_checkbutton = ttk.Checkbutton(
            left, text="置顶", variable=self.topmost_var
        )
        self.topmost_checkbutton.pack(anchor="w")

        card = ttk.Frame(body, style="Panel.TFrame", padding=10)
        card.grid(row=0, column=1, sticky="nsew")
        card.grid_columnconfigure(1, weight=0)
        card.grid_columnconfigure(3, weight=1)
        ttk.Label(card, textvariable=self.file_info_var, style="Panel.TLabel", anchor="w").grid(
            row=0, column=0, columnspan=4, sticky="we", pady=(0, 8)
        )

        ttk.Label(card, text="倍速", style="Panel.TLabel").grid(row=1, column=0, sticky="w")
        self.speed_entry = ttk.Entry(card, textvariable=self.speed_var, width=6)
        self.speed_entry.grid(row=1, column=1, sticky="w", padx=(2, 10), pady=2)
        ttk.Label(card, text="循环次数（0 表示无限）", style="Panel.TLabel").grid(
            row=1, column=2, sticky="w"
        )
        self.loops_entry = ttk.Entry(card, textvariable=self.loops_var, width=6)
        self.loops_entry.grid(row=1, column=3, sticky="w", padx=(2, 0), pady=2)

        ttk.Label(card, text="循环间隔（毫秒）", style="Panel.TLabel").grid(
            row=2, column=0, sticky="w"
        )
        self.interval_entry = ttk.Entry(card, textvariable=self.interval_var, width=6)
        self.interval_entry.grid(row=2, column=1, sticky="w", padx=(2, 10), pady=2)
        ttk.Label(card, text="字号", style="Panel.TLabel").grid(row=2, column=2, sticky="w")
        self.font_scale_combo = ttk.Combobox(
            card,
            textvariable=self.font_scale_var,
            values=[label for _, label in FONT_SCALE_LABELS],
            state="readonly",
            width=8,
        )
        self.font_scale_combo.grid(row=2, column=3, sticky="w", padx=(2, 0), pady=2)

        button_row = ttk.Frame(card, style="Panel.TFrame")
        button_row.grid(row=3, column=0, columnspan=4, sticky="w", pady=(10, 0))
        self.open_button = ttk.Button(
            button_row, text="导入", style="Quiet.TButton", command=self._on_open_button
        )
        self.save_button = ttk.Button(
            button_row, text="导出", style="Quiet.TButton", command=self._on_save_button
        )
        self.edit_button = ttk.Button(
            button_row, text="编辑", style="Quiet.TButton", command=self._on_edit_button
        )
        self.help_button = ttk.Button(
            button_row, text="帮助", style="Quiet.TButton", command=self._on_help_button
        )
        for button in (
            self.open_button,
            self.save_button,
            self.edit_button,
            self.help_button,
        ):
            button.pack(side="left", padx=(0, 4))

        status_bar = ttk.Frame(self.root, padding=(12, 4))
        status_bar.pack(side="bottom", fill="x")
        self.hint_label = ttk.Label(
            status_bar, textvariable=self.hint_var, style="Muted.TLabel", anchor="w"
        )
        self.hint_label.pack(side="left", fill="x", expand=True)
        self.theme_button = ttk.Button(
            status_bar,
            text=self._theme_button_text(),
            style="Quiet.TButton",
            command=self._on_theme_button,
        )
        self.theme_button.pack(side="right")

        try:
            self.root.bind("<F1>", self._on_help_key)
        except Exception:
            pass

        self._apply_window_geometry()
        self._apply_topmost()
        self._set_state("就绪")
        self._set_busy_state()

    def _on_banner_configure(self, event=None):
        """状态文字随横幅宽度换行，避免固定 wraplength 在大字号下被裁切。"""
        width = int(getattr(event, "width", 0) or 0)
        wraplength = max(240, width - 40)
        if wraplength == self._status_wraplength:
            return
        self._status_wraplength = wraplength
        try:
            self.status_label.configure(wraplength=wraplength)
        except Exception:
            pass

    # ---------- 主题、置顶、字号与窗口记忆 ----------
    def _theme_button_text(self):
        return "主题：浅色" if self._theme_name == "light" else "主题：深色"

    def _on_theme_button(self):
        try:
            self.apply_theme("dark" if self._theme_name == "light" else "light")
        except Exception:
            pass

    def apply_theme(self, name):
        """切换浅色 / 深色主题并写回配置。"""
        theme_name = name if name in model.UI_THEMES else model.DEFAULT_THEME
        self._theme_name = theme_name
        theme.apply_theme(self.root, theme_name, model.ui_font_scale(self.config))
        self.config["ui"]["theme"] = theme_name
        self._save_config_quietly()
        try:
            self.theme_button.configure(text=self._theme_button_text())
        except Exception:
            pass
        self.set_status("已切换到%s主题" % ("浅色" if theme_name == "light" else "深色"))
        if self.editor is not None:
            try:
                self.editor.refresh_list()
            except Exception:
                pass
        if self.help_window is not None:
            try:
                self.help_window._configure_tags()
            except Exception:
                pass

    def _apply_topmost(self):
        try:
            self.root.attributes("-topmost", bool(self.topmost_var.get()))
        except Exception as exc:
            self._append_log("设置窗口置顶失败：%s" % exc)

    def _on_topmost_changed(self, *_args):
        value = bool(self.topmost_var.get())
        self._apply_topmost()
        self.config["ui"]["always_on_top"] = "1" if value else "0"
        self._save_config_quietly()
        self.set_status("窗口已置顶" if value else "窗口已取消置顶")

    def _on_font_scale_changed(self, *_args):
        scale = _font_scale_from_label(self.font_scale_var.get())
        self._font_scale = scale
        theme.set_font_scale(self.root, scale)
        self.config["ui"]["font_scale"] = str(scale)
        self._save_config_quietly()
        self.set_status("字号已调整为 %s" % _font_scale_label(scale))
        self._apply_window_geometry()

    def _save_config_quietly(self):
        try:
            model.save_config(self.config, self._config_path)
        except Exception as exc:
            self._append_log("写入配置失败：%s" % exc)

    def _geometry_is_usable(self, geometry):
        match = _GEOMETRY_RE.match(geometry or "")
        if not match:
            return False
        width, height = int(match.group(1)), int(match.group(2))
        if width < MIN_WINDOW_WIDTH or height < MIN_WINDOW_HEIGHT:
            return False
        x = int(match.group(3)) if match.group(3) else 0
        y = int(match.group(4)) if match.group(4) else 0
        if x < 0 or y < 0:
            return False
        screen_width, screen_height = winapi.get_screen_size()
        return x + width <= int(screen_width) and y + height <= int(screen_height)

    def _apply_window_geometry(self):
        """应用记忆的窗口位置大小；尺寸不小于内容所需，避免大字号下裁切。"""
        geometry = model.ui_window_geometry(self.config)
        if not self._geometry_is_usable(geometry):
            geometry = DEFAULT_WINDOW_GEOMETRY
        match = _GEOMETRY_RE.match(geometry)
        width, height = _content_fitted_size(
            self.root, int(match.group(1)), int(match.group(2))
        )
        offset = ""
        if match.group(3) or match.group(4):
            x, y = _clamped_position(
                match.group(3) or 0, match.group(4) or 0, width, height
            )
            offset = "+%d+%d" % (x, y)
        try:
            self.root.geometry("%dx%d%s" % (width, height, offset))
        except Exception:
            pass

    def _remember_window_geometry(self):
        try:
            if self.root.state() in ("withdrawn", "iconic"):
                return
            geometry = self.root.geometry()
        except Exception:
            return
        if not geometry:
            return
        self.config["ui"]["window_geometry"] = geometry
        self._save_config_quietly()

    def _update_file_info(self):

        if self.flow is None:
            text = "当前：未导入动作流"
        else:
            steps = self.flow.get("steps")
            count = len(steps) if isinstance(steps, list) else 0
            text = "当前：%s（%d 步）" % (self.flow_path or "未导出", count)
        try:
            self.file_info_var.set(text)
        except Exception:
            pass

    # ---------- 按钮安全包装 ----------
    def _on_record_button(self):
        try:
            if self.recording:
                self.stop_recording()
            else:
                self.start_recording()
        except Exception:
            pass

    def _on_play_button(self):
        try:
            if self.playing:
                self.stop_playback()
            else:
                self.start_playback()
        except Exception:
            pass

    def _on_open_button(self):
        try:
            self.open_file()
        except Exception:
            pass

    def _on_save_button(self):
        try:
            self.save_file()
        except Exception:
            pass

    def _on_edit_button(self):
        try:
            self.open_editor()
        except Exception:
            pass

    def _on_help_button(self):
        try:
            self.open_help()
        except Exception:
            pass

    def _on_help_key(self, event=None):
        try:
            self.open_help()
        except Exception:
            pass
        return "break"

    # ---------- 热键与日志 ----------
    def _start_hotkeys(self):
        combos = model.hotkeys_from_config(self.config)
        bindings = {
            HK_RECORD: combos["record"],
            HK_PLAY: combos["play"],
            HK_WAIT_AT_CURSOR: combos["wait_at_cursor"],
        }
        manager = winapi.HotkeyManager(self._on_hotkey, bindings)
        self.hotkeys = manager
        try:
            manager.start()
        except Exception as exc:
            self.set_status("热键注册失败（可能被占用）：%s" % exc)
            self._append_log("热键管理器启动失败：%s" % exc)
            return
        failed = list(getattr(manager, "failed", []) or [])
        if failed:
            _, first_combo, _ = failed[0]
            self.set_status("热键 %s 注册失败（可能被占用）" % first_combo)
            for _, combo, reason in failed:
                self._append_log("热键 %s 注册失败（可能被占用）：%s" % (combo, reason))

    def _on_hotkey(self, hotkey_id):
        # 热键线程只入队，所有 tkinter 操作留在主线程
        try:
            self._queue.put(("hotkey", int(hotkey_id)))
        except Exception:
            pass

    def _append_log(self, message):
        try:
            logger = model.RunLogger(self.log_path or model.log_path())
            try:
                logger.info(message)
            finally:
                logger.close()
        except Exception:
            pass

    # ---------- 状态与设置 ----------
    def set_status(self, text):
        try:
            self.status_var.set(str(text))
        except Exception:
            pass

    def _parse_settings(self):
        errors = []
        speed = None
        loops = None
        interval = None

        raw_speed = self.speed_var.get().strip()
        try:
            speed_value = float(raw_speed)
            if not math.isfinite(speed_value) or speed_value < 0.1 or speed_value > 10:
                raise ValueError
            speed = speed_value
        except Exception:
            errors.append("倍速必须是 0.1 到 10 之间的数字")

        raw_loops = self.loops_var.get().strip()
        if _INT_RE.match(raw_loops):
            loops_value = int(raw_loops)
            if loops_value >= 0:
                loops = loops_value
            else:
                errors.append("循环次数必须是不小于 0 的整数")
        else:
            errors.append("循环次数必须是不小于 0 的整数")

        raw_interval = self.interval_var.get().strip()
        if _INT_RE.match(raw_interval):
            interval_value = int(raw_interval)
            if interval_value >= 0:
                interval = interval_value
            else:
                errors.append("循环间隔必须是不小于 0 的整数（毫秒）")
        else:
            errors.append("循环间隔必须是不小于 0 的整数（毫秒）")

        if errors:
            return None, errors
        return {
            "speed": speed,
            "loops": loops,
            "loop_interval_ms": interval,
        }, []

    def sync_settings_from_ui(self, strict=True):
        settings, errors = self._parse_settings()
        if settings is None:
            self._parsed_settings = None
            if strict:
                try:
                    messagebox.showerror("设置错误", "\n".join(errors))
                except Exception:
                    pass
            return False
        self._parsed_settings = dict(settings)
        if self.flow is not None:
            existing = self.flow.get("settings")
            merged = dict(existing) if isinstance(existing, dict) else {}
            merged.update(settings)
            self.flow["settings"] = merged
        return True

    def _set_state(self, name):
        """统一更新状态徽标、横幅底色与底部提示。"""
        key = name if name in _STATE_BANNER else "就绪"
        try:
            self.state_var.set(key)
            styles = theme.banner_styles(_STATE_BANNER[key])
            self.banner_frame.configure(style=styles["frame"])
            self.state_label.configure(style=styles["title"])
            self.status_label.configure(style=styles["text"])
            self.progress_label.configure(style=styles["small"])
        except Exception:
            pass
        self._update_hint()

    def _update_hint(self):
        combos = model.hotkeys_from_config(self.config)
        if self.recording:
            text = "录制中 · %s 停止 · %s 插入等待区域" % (
                combos["record"],
                combos["wait_at_cursor"],
            )
        elif self.playing:
            if self._esc_available:
                text = "回放中 · %s 停止 · 连按两次 Esc 紧急停止" % combos["play"]
            else:
                text = "回放中 · %s 停止 · Esc 保底退出不可用" % combos["play"]
        else:
            text = "就绪 · %s 录制 · %s 回放" % (combos["record"], combos["play"])
        try:
            self.hint_var.set(text)
        except Exception:
            pass

    def _show_progress_bar(self, visible):
        try:
            if visible:
                self.progress_bar.grid()
            else:
                self.progress_bar.grid_remove()
        except Exception:
            pass

    def _update_playback_progress(self, index):
        total = max(1, self._playback_total_steps)
        try:
            self.progress_bar.configure(maximum=total, value=index + 1)
        except Exception:
            pass
        if self._playback_loops == 0:
            loop_text = "第 %d 轮（无限）" % self._current_loop
        else:
            loop_text = "第 %d/%d 轮" % (self._current_loop, self._playback_loops)
        try:
            self.progress_var.set("第 %d/%d 步 · %s" % (index + 1, total, loop_text))
        except Exception:
            pass

    def _set_busy_state(self):
        try:
            busy = self.recording or self.playing
            if self.recording:
                self.record_button.configure(
                    text="停止录制", state="normal", style="Danger.TButton"
                )
            else:
                self.record_button.configure(
                    text="录制",
                    state="disabled" if self.playing else "normal",
                    style="Primary.TButton",
                )
            if self.playing:
                self.play_button.configure(
                    text="停止回放", state="normal", style="Danger.TButton"
                )
            else:
                self.play_button.configure(
                    text="回放",
                    state="disabled" if self.recording else "normal",
                    style="Primary.TButton",
                )
            others_state = "disabled" if busy else "normal"
            for button in (
                self.open_button,
                self.save_button,
                self.edit_button,
                self.help_button,
            ):
                button.configure(state=others_state)
            self.topmost_checkbutton.configure(state=others_state)
            self.theme_button.configure(state=others_state)
            # 只读下拉框恢复时必须回到 readonly，否则会变成可编辑
            self.font_scale_combo.configure(state="disabled" if busy else "readonly")
        except Exception:
            pass
        self._update_hint()

    # ---------- Esc 保底退出 ----------
    def _esc_watcher_start(self):
        """回放受理后安装 Esc 监视器；失败只提示并记日志，不中断回放。"""
        safety = model.safety_settings(self.config)
        self._esc_available = bool(safety["enabled"])
        self._esc_error = None
        if not self._esc_available:
            return
        watcher = estop.EscStopWatcher(self._on_esc_stop, safety["double_ms"])
        try:
            watcher.start()
        except Exception as exc:
            self._esc_available = False
            self._esc_error = str(exc)
            self._append_log("Esc 保底退出不可用：%s" % exc)
            return
        self.esc_watcher = watcher

    def _esc_watcher_stop(self):
        """幂等地停掉并清空 Esc 监视器。"""
        watcher = self.esc_watcher
        self.esc_watcher = None
        if watcher is None:
            return
        try:
            watcher.stop()
        except Exception as exc:
            self._append_log("停止 Esc 监视器失败：%s" % exc)

    def _with_esc_note(self, text):
        """Esc 监视器安装失败时在状态文案后追加降级提示。"""
        if not self._esc_error:
            return text
        return "%s（Esc 保底退出不可用：%s）" % (text, self._esc_error)

    def _on_esc_stop(self):
        """钩子线程调用：只做线程安全操作，不碰 tkinter。"""
        self._esc_stopped = True
        if not self._counting_down and self.stop_event is not None:
            self.stop_event.set()
        try:
            self._queue.put(("esc_stop",))
        except Exception:
            pass

    def _handle_esc_stop_event(self):
        if self._counting_down:
            self._cancel_countdown(
                "已紧急停止（连按两次 Esc）", "回放倒计时被 Esc 取消"
            )
            return
        if not self.playing:
            return
        self.set_status("已通过连按两次 Esc 紧急停止")
        if self._last_step_index < 0:
            self._append_log("回放被 Esc 保底退出中止（尚未执行步骤）")
        else:
            self._append_log(
                "回放被 Esc 保底退出中止（第 %d 步）" % (self._last_step_index + 1)
            )

    # ---------- 录制 ----------
    def start_recording(self):
        if (
            self.recording
            or self.playing
            or self.editor is not None
            or self.help_window is not None
        ):
            return False
        if not self.sync_settings_from_ui(strict=True):
            return False
        try:
            new_recorder = Recorder(self.config)
            new_recorder.start()
        except Exception as exc:
            self.recorder = None
            try:
                messagebox.showerror("录制失败", str(exc))
            except Exception:
                pass
            self._set_state("失败")
            return False
        self.recorder = new_recorder
        self.recording = True
        self._last_record_count = 0
        self._last_record_error = None
        self._show_progress_bar(False)
        self.progress_var.set("已记录 0 步")
        self._set_busy_state()
        self._set_state("录制中")
        hotkey_combo = model.hotkeys_from_config(self.config).get("record", "Ctrl+Alt+F9")
        self.set_status("录制中…（按 %s 或点停止结束）" % hotkey_combo)
        return True

    def stop_recording(self):
        if not self.recording:
            return
        recorder = self.recorder
        steps = []
        stop_error = None
        try:
            if recorder is not None:
                steps = recorder.stop()
            if steps is None:
                steps = []
        except Exception as exc:
            stop_error = exc
            try:
                steps = recorder.get_steps() if recorder is not None else []
            except Exception:
                steps = []
        finally:
            # 无论 Recorder.stop 是否异常，都要恢复界面状态
            self.recorder = None
            self.recording = False
            self._set_busy_state()

        if stop_error is not None:
            self._append_log("停止录制时发生异常：%s" % stop_error)

        if self.sync_settings_from_ui(strict=False):
            settings = dict(self._parsed_settings or model.DEFAULT_SETTINGS)
        else:
            settings = dict(model.DEFAULT_SETTINGS)
        name = os.path.basename(self.flow_path) if self.flow_path else "未命名"
        flow = model.new_flow(name, winapi.get_screen_size())
        flow["settings"] = settings
        flow["steps"] = list(steps)
        self.flow = flow
        self.flow_path = None
        self._update_file_info()
        self._show_progress_bar(True)
        try:
            self.progress_bar.configure(maximum=1, value=0)
        except Exception:
            pass
        self.progress_var.set("")
        self._set_state("就绪")
        self.set_status("录制完成：%d 步（未导出）" % len(steps))

    # ---------- 回放 ----------
    def start_playback(self, flow=None, start_index=0, hide_main=False, on_finished=None):
        if self.recording or self.playing or self.help_window is not None:
            return False

        if flow is None:
            if self.flow is None:
                messagebox.showwarning("无法回放", "没有可回放的步骤")
                return False
            if not self.sync_settings_from_ui(strict=True):
                return False
            playback_flow = self.flow
        else:
            playback_flow = flow

        if not isinstance(playback_flow, dict):
            messagebox.showwarning("无法回放", "没有可回放的步骤")
            return False
        steps = playback_flow.get("steps")
        if not isinstance(steps, list) or not steps:
            messagebox.showwarning("无法回放", "没有可回放的步骤")
            return False
        try:
            start_index = int(start_index)
        except Exception:
            start_index = 0
        if start_index < 0 or start_index >= len(steps):
            messagebox.showwarning("无法回放", "没有可回放的步骤")
            return False

        meta = playback_flow.get("meta")
        if isinstance(meta, dict):
            recorded_screen = meta.get("screen")
            if isinstance(recorded_screen, dict):
                try:
                    recorded_w = int(recorded_screen.get("width"))
                    recorded_h = int(recorded_screen.get("height"))
                except Exception:
                    recorded_w = recorded_h = 0
                if recorded_w > 0 and recorded_h > 0:
                    current_w, current_h = winapi.get_screen_size()
                    if (recorded_w, recorded_h) != (int(current_w), int(current_h)):
                        prompt = (
                            "当前屏幕 %dx%d 与动作流记录的 %dx%d 不一致，坐标和颜色可能偏移。仍要回放吗？"
                            % (int(current_w), int(current_h), recorded_w, recorded_h)
                        )
                        if not messagebox.askokcancel("分辨率不一致", prompt):
                            return False

        stop_event = threading.Event()
        self.stop_event = stop_event
        self.playing = True
        self._esc_stopped = False
        self._esc_watcher_start()
        self._pending_playback = {
            "flow": playback_flow,
            "start_index": start_index,
            "hide_main": bool(hide_main),
            "on_finished": on_finished,
        }
        self._last_step_index = -1
        self._current_loop = 1
        self._playback_total_steps = len(steps)
        try:
            self._playback_loops = int(model.get_settings(playback_flow)["loops"])
        except Exception:
            self._playback_loops = 1
        self._show_progress_bar(True)
        try:
            self.progress_bar.configure(maximum=max(1, len(steps)), value=0)
        except Exception:
            pass
        self._set_busy_state()
        if hide_main:
            try:
                self.root.withdraw()
            except Exception:
                pass

        countdown_ms = model.playback_countdown_ms(self.config)
        if countdown_ms <= 0:
            self._begin_playback()
            return True

        self._counting_down = True
        self._countdown_remaining_ms = countdown_ms
        self._append_log("回放倒计时 %d 毫秒" % countdown_ms)
        seconds_text = display.format_number(countdown_ms / 1000.0)
        if self._esc_available:
            cancel_hint = "（连按两次 Esc 或点“停止回放”取消）"
        else:
            cancel_hint = "（点“停止回放”取消）"
        self.set_status(
            self._with_esc_note(
                "回放将在 %s 秒后开始…%s" % (seconds_text, cancel_hint)
            )
        )
        self._set_state("即将回放")
        try:
            self._countdown_job = self.root.after(
                COUNTDOWN_TICK_MS, self._countdown_tick
            )
        except Exception:
            # 定时器不可用时直接开播，避免界面卡在倒计时
            self._countdown_job = None
            self._counting_down = False
            self._begin_playback()
        return True

    def _begin_playback(self):
        """倒计时结束（或未启用倒计时）后真正启动回放线程。"""
        pending = self._pending_playback
        self._pending_playback = None
        if pending is None:
            return
        playback_flow = pending["flow"]
        start_index = pending["start_index"]
        hide_main = pending["hide_main"]
        on_finished = pending["on_finished"]
        stop_event = self.stop_event
        log_target = self.log_path or model.log_path()
        total_steps = len(playback_flow.get("steps") or [])

        def worker():
            logger = None
            result = None
            try:
                try:
                    logger = model.RunLogger(log_target)
                except Exception:
                    logger = None

                def on_step(index, step_type, step_result, elapsed_ms, extra):
                    try:
                        self._queue.put(
                            ("step", index, step_type, step_result, elapsed_ms, extra)
                        )
                    except Exception:
                        pass

                def on_loop(executed_loops):
                    try:
                        self._queue.put(("loop", executed_loops))
                    except Exception:
                        pass

                try:
                    result = player.play_flow(
                        playback_flow,
                        stop_event,
                        logger=logger,
                        on_step=on_step,
                        start_index=start_index,
                        on_loop=on_loop,
                    )
                except Exception as exc:
                    result = player.PlayResult(
                        status="failed",
                        executed_loops=0,
                        total_steps=total_steps,
                        error="未预期错误: %s" % exc,
                    )
            except Exception as exc:
                result = player.PlayResult(
                    status="failed",
                    executed_loops=0,
                    total_steps=total_steps,
                    error="未预期错误: %s" % exc,
                )
            finally:
                if logger is not None:
                    try:
                        logger.close()
                    except Exception:
                        pass
                # 兜底停监视器：正常路径由 _on_play_done 负责，这里防止回放线程异常时钩子残留
                self._esc_watcher_stop()
                if result is None:
                    result = player.PlayResult(
                        status="failed",
                        executed_loops=0,
                        total_steps=total_steps,
                        error="未预期错误: 回放未返回结果",
                    )
                try:
                    self._queue.put(("play_done", result, hide_main, on_finished))
                except Exception:
                    pass

        thread = threading.Thread(target=worker, name="Playback", daemon=True)
        self.player_thread = thread
        thread.start()
        self.set_status(self._with_esc_note("回放中…"))
        self._set_state("回放中")

    def _countdown_tick(self):
        self._countdown_job = None
        if not self._counting_down:
            return
        self._countdown_remaining_ms -= COUNTDOWN_TICK_MS
        if self._countdown_remaining_ms <= 0:
            self._counting_down = False
            self._begin_playback()
            return
        try:
            self._countdown_job = self.root.after(
                COUNTDOWN_TICK_MS, self._countdown_tick
            )
        except Exception:
            self._countdown_job = None

    def _cancel_countdown(self, status_text, log_message):
        """取消回放倒计时并恢复界面状态；只在主线程调用。"""
        pending = self._pending_playback
        self._pending_playback = None
        job = self._countdown_job
        self._countdown_job = None
        self._counting_down = False
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
        self._esc_watcher_stop()
        self.playing = False
        self.stop_event = None
        self._set_busy_state()
        self._set_state("就绪")
        self.set_status(status_text)
        self._append_log(log_message)
        if pending is None:
            return
        if pending["hide_main"]:
            try:
                if self.root.state() == "withdrawn":
                    self.root.deiconify()
            except Exception:
                pass
        on_finished = pending["on_finished"]
        if on_finished is not None:
            try:
                on_finished(
                    player.PlayResult(
                        status="aborted",
                        executed_loops=0,
                        total_steps=len(pending["flow"].get("steps") or []),
                        elapsed_ms=0.0,
                    )
                )
            except Exception:
                pass

    def stop_playback(self):
        if self._counting_down:
            self._cancel_countdown("已取消回放", "回放倒计时被取消")
            return
        if self.stop_event is not None:
            self.stop_event.set()
            self.set_status("正在停止…")
            self._set_state("正在停止")

    # ---------- 队列轮询 ----------
    def _poll_queue(self):
        self._poll_job = None
        try:
            try:
                self._update_recording_status()
            except Exception:
                pass
            while True:
                try:
                    event = self._queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self._handle_queue_event(event)
                except Exception:
                    pass
        finally:
            if not self._closed:
                try:
                    self._poll_job = self.root.after(POLL_INTERVAL_MS, self._poll_queue)
                except Exception:
                    self._poll_job = None

    def _handle_queue_event(self, event):
        if not isinstance(event, tuple) or not event:
            return
        kind = event[0]
        if kind == "hotkey" and len(event) >= 2:
            self._route_hotkey(event[1])
        elif kind == "step" and len(event) >= 4:
            index = event[1]
            step_type = event[2]
            step_result = event[3]
            try:
                index = int(index)
            except Exception:
                index = -1
            self.set_status(
                "回放中：第 %d 步 %s（%s）"
                % (
                    index + 1,
                    display.step_type_label(step_type),
                    display.result_label(step_result),
                )
            )
            self._last_step_index = index
            self._update_playback_progress(index)
        elif kind == "loop" and len(event) >= 2:
            try:
                executed_loops = int(event[1])
            except Exception:
                return
            self._current_loop = executed_loops + 1
            if self._playback_loops > 0:
                self._current_loop = min(self._current_loop, self._playback_loops)
            self._update_playback_progress(max(self._last_step_index, 0))
        elif kind == "esc_stop":
            self._handle_esc_stop_event()
        elif kind == "play_done" and len(event) >= 4:
            self._on_play_done(event[1], event[2], event[3])

    def _route_hotkey(self, hotkey_id):
        # 帮助窗口是模态窗口，打开期间不响应录制/回放热键
        if self.help_window is not None and hotkey_id in (HK_RECORD, HK_PLAY):
            return
        if hotkey_id == HK_RECORD:
            if self.recording:
                self.stop_recording()
            elif not self.playing and self.editor is None:
                self.start_recording()
        elif hotkey_id == HK_PLAY:
            if self.recording or self.editor is not None:
                return
            if self.playing:
                self.stop_playback()
            else:
                self.start_playback()
        elif hotkey_id == HK_WAIT_AT_CURSOR:
            if self.recording and self.recorder is not None:
                try:
                    self.recorder.request_insert_wait_at_cursor()
                except Exception:
                    pass

    def _update_recording_status(self):
        if not self.recording or self.recorder is None:
            return
        try:
            steps = self.recorder.get_steps()
        except Exception:
            return
        count = len(steps) if isinstance(steps, list) else 0
        error = getattr(self.recorder, "last_error", None)
        if error and error != self._last_record_error:
            self._last_record_error = error
            self._last_record_count = count
            self.set_status(
                "录制中…已记录 %d 步（等待条件插入失败：%s）" % (count, error)
            )
        elif count != self._last_record_count or error != self._last_record_error:
            self._last_record_count = count
            self._last_record_error = error
            text = "录制中…已记录 %d 步" % count
            if error:
                text += "（等待条件插入失败：%s）" % error
            self.set_status(text)
        progress_text = "已记录 %d 步" % count
        if self.progress_var.get() != progress_text:
            self.progress_var.set(progress_text)

    def _on_play_done(self, result, hide_main, on_finished):
        self.playing = False
        self.stop_event = None
        self.player_thread = None
        self._esc_watcher_stop()
        if hide_main:
            try:
                if self.root.state() == "withdrawn":
                    self.root.deiconify()
            except Exception:
                pass
        self._set_busy_state()
        status = getattr(result, "status", None)
        executed_loops = int(getattr(result, "executed_loops", 0) or 0)
        if status == "completed":
            self.set_status(
                "回放完成（%d 轮，耗时 %.1f 毫秒）"
                % (executed_loops, float(getattr(result, "elapsed_ms", 0.0)))
            )
            self._set_state("已完成")
            self.progress_var.set("已完成 %d 轮" % executed_loops)
        elif status == "aborted":
            if self._esc_stopped:
                self.set_status("已紧急停止（连按两次 Esc）")
            else:
                self.set_status("已停止")
            self._set_state("就绪")
            step_no = self._last_step_index + 1
            self.progress_var.set(
                "已停止于第 %d 步" % step_no if step_no > 0 else "已停止"
            )
        elif status == "failed":
            error_text = getattr(result, "error", None) or "回放失败"
            self.set_status("回放失败：%s" % error_text)
            self._set_state("失败")
            try:
                messagebox.showerror("回放失败", error_text)
            except Exception:
                pass
        else:
            self.set_status("回放结束")
            self._set_state("就绪")
        if on_finished is not None:
            try:
                on_finished(result)
            except Exception:
                pass

    # ---------- 导入 / 导出 ----------
    def _last_file_dir(self):
        last_file = ""
        try:
            ui_section = self.config.get("ui")
            if isinstance(ui_section, dict):
                last_file = ui_section.get("last_file", "") or ""
        except Exception:
            last_file = ""
        if last_file:
            directory = os.path.dirname(last_file)
            if directory and os.path.isdir(directory):
                return directory
        return os.getcwd()

    def _remember_last_file(self, path):
        try:
            ui_section = self.config.get("ui")
            if not isinstance(ui_section, dict):
                ui_section = {}
                self.config["ui"] = ui_section
            ui_section["last_file"] = path
            model.save_config(self.config, self._config_path)
        except Exception as exc:
            self._append_log("写入配置失败：%s" % exc)

    def open_file(self, path=None):
        if path is None:
            path = filedialog.askopenfilename(
                title="导入动作流",
                filetypes=[
                    ("动作流文件", "*.macro.json"),
                    ("JSON 文件", "*.json"),
                    ("所有文件", "*.*"),
                ],
                initialdir=self._last_file_dir(),
            )
            if not path:
                return False
        try:
            flow = model.load_flow(path)
        except model.FlowError as exc:
            try:
                messagebox.showerror("导入失败", "\n".join(exc.errors))
            except Exception:
                pass
            return False
        except Exception as exc:
            try:
                messagebox.showerror("导入失败", str(exc))
            except Exception:
                pass
            return False
        self.flow = flow
        self.flow_path = path
        settings = model.get_settings(flow)
        self.speed_var.set(str(settings.get("speed", 1.0)))
        self.loops_var.set(str(settings.get("loops", 1)))
        self.interval_var.set(str(settings.get("loop_interval_ms", 0)))
        self.set_status(
            "已导入 %s（%d 步）" % (os.path.basename(path), len(flow.get("steps", [])))
        )
        self._remember_last_file(path)
        self._update_file_info()
        return True

    def save_file(self, path=None):
        if self.flow is None:
            try:
                messagebox.showwarning("无法导出", "还没有可导出的动作流")
            except Exception:
                pass
            return False
        if not self.sync_settings_from_ui(strict=True):
            return False
        if path is None:
            path = self.flow_path
        if not path:
            path = filedialog.asksaveasfilename(
                title="导出动作流",
                defaultextension=".macro.json",
                filetypes=[
                    ("动作流文件", "*.macro.json"),
                    ("JSON 文件", "*.json"),
                    ("所有文件", "*.*"),
                ],
            )
            if not path:
                return False
        try:
            model.save_flow(path, self.flow)
        except model.FlowError as exc:
            try:
                messagebox.showerror("导出失败", "\n".join(exc.errors))
            except Exception:
                pass
            return False
        except Exception as exc:
            try:
                messagebox.showerror("导出失败", str(exc))
            except Exception:
                pass
            return False
        self.flow_path = path
        self.set_status("已导出：%s" % path)
        self._remember_last_file(path)
        self._update_file_info()
        return True

    # ---------- 编辑窗口 ----------
    def open_editor(self):
        if self.recording or self.playing or self.help_window is not None:
            return None
        if self.editor is not None:
            try:
                self.editor.lift()
                self.editor.focus_force()
            except Exception:
                pass
            return self.editor
        if not self.sync_settings_from_ui(strict=True):
            return None
        if self.flow is None:
            flow = model.new_flow("未命名", winapi.get_screen_size())
            settings = self._parsed_settings or dict(model.DEFAULT_SETTINGS)
            flow["settings"] = dict(settings)
            self.flow = flow
            self.flow_path = None
            self._update_file_info()

        def on_apply(working_flow):
            self.flow = copy.deepcopy(working_flow)
            self.set_status("编辑已应用（未导出）")
            self._update_file_info()

        def on_close():
            self.editor = None
            self._set_busy_state()

        try:
            editor = EditorWindow(self, copy.deepcopy(self.flow), on_apply, on_close)
        except Exception as exc:
            try:
                messagebox.showerror("无法编辑", str(exc))
            except Exception:
                pass
            return None
        self.editor = editor
        return editor

    # ---------- 帮助 ----------
    def open_help(self):
        """打开内置使用说明窗口；已打开则前置，忙碌或已有其它窗口时返回 None。"""
        if self.recording or self.playing or self.editor is not None:
            return None
        if self.help_window is not None:
            try:
                self.help_window.lift()
                self.help_window.focus_force()
            except Exception:
                pass
            return self.help_window
        try:
            window = HelpWindow(self, on_close=self._on_help_closed)
        except Exception as exc:
            try:
                messagebox.showerror("无法打开帮助", str(exc))
            except Exception:
                pass
            return None
        self.help_window = window
        return window

    def _on_help_closed(self):
        self.help_window = None
        self._set_busy_state()
        try:
            if not self._closed:
                self.root.focus_force()
        except Exception:
            pass

    # ---------- 关闭 ----------
    def close(self):
        if self._closed:
            return
        self._closed = True
        self._remember_window_geometry()
        if self._countdown_job is not None:
            try:
                self.root.after_cancel(self._countdown_job)
            except Exception:
                pass
            self._countdown_job = None
        self._counting_down = False
        self._pending_playback = None
        self._esc_watcher_stop()
        try:
            if self.recording:
                recorder = self.recorder
                self.recorder = None
                self.recording = False
                if recorder is not None:
                    try:
                        recorder.stop()
                    except Exception:
                        pass
        except Exception:
            pass
        try:
            if self.stop_event is not None:
                self.stop_event.set()
            thread = self.player_thread
            if thread is not None and thread.is_alive() and thread is not threading.current_thread():
                thread.join(timeout=2.0)
        except Exception:
            pass
        self.recording = False
        self.playing = False
        self.stop_event = None
        self.player_thread = None
        try:
            editor = self.editor
            self.editor = None
            if editor is not None:
                editor.destroy()
        except Exception:
            pass
        try:
            help_window = self.help_window
            self.help_window = None
            if help_window is not None:
                help_window.close()
        except Exception:
            pass
        try:
            if self.hotkeys is not None:
                self.hotkeys.stop(timeout=1.5)
        except Exception:
            pass
        try:
            if self._poll_job is not None:
                self.root.after_cancel(self._poll_job)
                self._poll_job = None
        except Exception:
            pass
        try:
            self.root.destroy()
        except Exception:
            pass


def _fmt_number(value):
    return display.format_number(value)


def _combo_display_label(value, label_func, from_func, default):
    """把英文规范值转成中文下拉显示值；未知值回退到默认选项。"""
    text = label_func(value)
    if from_func(text) is None:
        text = label_func(default)
    return text


def _parse_choice_label(raw, default_display, from_func, field_label):
    """把中文下拉显示值转回英文规范值；非法选项抛出带中文标签的错误。"""
    text = str(raw or "").strip() or default_display
    value = from_func(text)
    if value is None:
        raise ValueError("%s 不是有效选项" % field_label)
    return value


def _create_capture_overlay(root_widget, hint_text):
    """创建全屏半透明遮罩与提示文字；事件绑定与显示由调用方完成。"""
    screen_w, screen_h = winapi.get_screen_size()
    overlay = tk.Toplevel(root_widget)
    try:
        overlay.overrideredirect(True)
    except Exception:
        pass
    try:
        overlay.geometry("%dx%d+0+0" % (int(screen_w), int(screen_h)))
    except Exception:
        pass
    try:
        overlay.attributes("-topmost", True)
    except Exception:
        pass
    try:
        overlay.attributes("-alpha", 0.25)
    except Exception:
        pass
    try:
        overlay.configure(bg="black")
    except Exception:
        pass

    canvas = tk.Canvas(overlay, bg="black", highlightthickness=0, cursor="crosshair")
    canvas.pack(fill="both", expand=True)
    # 遮罩是临时全屏控件：登记进主题，销毁时再注销，避免主题长期持有失效引用
    theme.track(canvas, "canvas")
    try:
        canvas.create_text(
            int(screen_w) // 2,
            40,
            text=hint_text,
            fill="#FFFF66",
            font="TinyTitle",
        )
    except Exception:
        try:
            canvas.create_text(
                int(screen_w) // 2,
                40,
                text=hint_text,
                fill="#FFFF66",
            )
        except Exception:
            pass
    return overlay, canvas, screen_w, screen_h


def _activate_overlay(overlay, canvas, root_widget):
    try:
        overlay.update_idletasks()
        try:
            overlay.lift()
        except Exception:
            pass
        try:
            overlay.focus_force()
        except Exception:
            pass
        try:
            canvas.focus_set()
        except Exception:
            pass
        try:
            overlay.grab_set()
        except Exception:
            pass
        root_widget.wait_window(overlay)
    except Exception:
        pass


def pick_point(root_widget):
    """全屏遮罩上单击目标位置，返回屏幕坐标 (x, y)；Esc 取消返回 None。"""
    overlay, canvas, _, _ = _create_capture_overlay(
        root_widget, "点击目标位置，Esc 取消"
    )
    state = {"point": None, "finished": False, "destroyed": False}

    def destroy_overlay():
        if state["destroyed"]:
            return
        state["destroyed"] = True
        theme.untrack(canvas)
        try:
            overlay.destroy()
        except Exception:
            pass

    def event_root_xy(event):
        rx = getattr(event, "x_root", None)
        ry = getattr(event, "y_root", None)
        if rx is None or ry is None:
            try:
                origin_x = overlay.winfo_rootx()
                origin_y = overlay.winfo_rooty()
            except Exception:
                origin_x = origin_y = 0
            rx = origin_x + int(getattr(event, "x", 0))
            ry = origin_y + int(getattr(event, "y", 0))
        return int(rx), int(ry)

    def on_click(event):
        if state["finished"]:
            return
        state["finished"] = True
        state["point"] = event_root_xy(event)
        destroy_overlay()

    def on_cancel(event=None):
        if state["finished"]:
            return
        state["finished"] = True
        state["point"] = None
        destroy_overlay()

    # 子控件事件会沿 bindtags 传播到 Toplevel，统一绑定在遮罩窗口上
    overlay.bind("<ButtonPress-1>", on_click)
    overlay.bind("<Escape>", on_cancel)

    try:
        _activate_overlay(overlay, canvas, root_widget)
    finally:
        destroy_overlay()

    point = state["point"]
    if point is None:
        return None
    return (int(point[0]), int(point[1]))


def pick_region(root_widget):
    """拖动框选屏幕区域并采样 5×5 基准颜色；取消/过小/失败返回 None。"""
    overlay, canvas, screen_w, screen_h = _create_capture_overlay(
        root_widget, "拖动鼠标框选等待区域，Esc 取消"
    )

    state = {
        "start": None,
        "start_canvas": None,
        "rect": None,
        "size_text": None,
        "region": None,
        "too_small": False,
        "cancelled": False,
        "finished": False,
        "destroyed": False,
    }

    def destroy_overlay():
        if state["destroyed"]:
            return
        state["destroyed"] = True
        theme.untrack(canvas)
        try:
            overlay.destroy()
        except Exception:
            pass

    def event_root_xy(event):
        rx = getattr(event, "x_root", None)
        ry = getattr(event, "y_root", None)
        if rx is None or ry is None:
            try:
                origin_x = overlay.winfo_rootx()
                origin_y = overlay.winfo_rooty()
            except Exception:
                origin_x = origin_y = 0
            rx = origin_x + int(getattr(event, "x", 0))
            ry = origin_y + int(getattr(event, "y", 0))
        return int(rx), int(ry)

    def on_press(event):
        if state["start"] is not None or state["finished"]:
            return
        x, y = event_root_xy(event)
        state["start"] = (x, y)
        canvas_x = int(getattr(event, "x", x))
        canvas_y = int(getattr(event, "y", y))
        state["start_canvas"] = (canvas_x, canvas_y)
        try:
            state["rect"] = canvas.create_rectangle(
                canvas_x, canvas_y, canvas_x, canvas_y, outline="#00FF66", width=2
            )
            state["size_text"] = canvas.create_text(
                canvas_x + 8, canvas_y + 8, text="0x0", fill="#FFFFFF", anchor="nw"
            )
        except Exception:
            pass

    def on_motion(event):
        if state["start"] is None or state["finished"]:
            return
        start_x, start_y = state["start"]
        x, y = event_root_xy(event)
        width = abs(x - start_x)
        height = abs(y - start_y)
        canvas_x = int(getattr(event, "x", 0))
        canvas_y = int(getattr(event, "y", 0))
        try:
            if state["rect"] is not None:
                state_canvas = state["start_canvas"] or (0, 0)
                canvas.coords(
                    state["rect"], state_canvas[0], state_canvas[1], canvas_x, canvas_y
                )
            if state["size_text"] is not None:
                canvas.itemconfigure(state["size_text"], text="%dx%d" % (width, height))
                canvas.coords(state["size_text"], canvas_x + 8, canvas_y + 8)
        except Exception:
            pass

    def on_release(event):
        if state["start"] is None or state["finished"]:
            return
        state["finished"] = True
        x, y = event_root_xy(event)
        start_x, start_y = state["start"]
        width = abs(x - start_x)
        height = abs(y - start_y)
        if width < 5 or height < 5:
            state["too_small"] = True
        else:
            state["region"] = {
                "x": int(min(start_x, x)),
                "y": int(min(start_y, y)),
                "w": int(width),
                "h": int(height),
            }
        destroy_overlay()

    def on_cancel(event=None):
        if state["finished"]:
            return
        state["finished"] = True
        state["cancelled"] = True
        destroy_overlay()

    # 子控件事件会沿 bindtags 传播到 Toplevel，统一绑定在遮罩窗口上
    overlay.bind("<ButtonPress-1>", on_press)
    overlay.bind("<B1-Motion>", on_motion)
    overlay.bind("<ButtonRelease-1>", on_release)
    overlay.bind("<Escape>", on_cancel)

    try:
        _activate_overlay(overlay, canvas, root_widget)
    finally:
        destroy_overlay()

    if state["too_small"]:
        try:
            messagebox.showwarning("区域太小", "等待区域至少 5×5 像素，请重新框选")
        except Exception:
            pass
        return None

    region = state["region"]
    if state["cancelled"] or region is None:
        return None

    # 遮罩已经销毁；等 250 ms 让桌面重绘后再取色，避免采到遮罩的残留颜色
    sample_state = {"done": False, "baseline": None, "error": None}

    def do_sample():
        try:
            sample_state["baseline"] = vision.sample_baseline(region)
        except Exception as exc:
            sample_state["error"] = exc
        finally:
            sample_state["done"] = True

    try:
        root_widget.after(250, do_sample)
    except Exception:
        return None
    deadline = time.monotonic() + 5.0
    while not sample_state["done"] and time.monotonic() < deadline:
        try:
            root_widget.update()
        except Exception:
            break
        time.sleep(0.005)

    if sample_state["error"] is not None or sample_state["baseline"] is None:
        error = sample_state["error"]
        text = str(error) if error is not None else "采样超时"
        try:
            messagebox.showerror("取色失败", text)
        except Exception:
            pass
        return None
    return region, sample_state["baseline"]


class EditorWindow(tk.Toplevel):
    def __init__(self, app, flow, on_apply, on_close=None):
        super().__init__(app.root)
        self.app = app
        self.flow = copy.deepcopy(flow)
        if not isinstance(self.flow.get("steps"), list):
            self.flow["steps"] = []
        self.steps = self.flow["steps"]
        self.on_apply = on_apply
        self.on_close = on_close
        self.selected_index = -1

        self.field_vars = {}
        self.enabled_var = None
        self.click_current_var = None
        self._click_coord_entries = []
        self._form_baseline = None
        self._form_step_type = None
        self._baseline_label_var = None
        self.test_result_var = tk.StringVar(master=self, value="")
        self.test_canvas = None
        self.test_button = None
        self.pick_region_button = None
        self._test_cells = []
        self._test_running = False
        self._test_job = None
        self._test_poll_ms = 100
        self._closed = False

        self.title("编辑动作流")
        self._window_width = EDITOR_DEFAULT_WIDTH
        self._window_height = EDITOR_DEFAULT_HEIGHT
        try:
            self.geometry(EDITOR_WINDOW_GEOMETRY)
            self.minsize(EDITOR_MIN_WIDTH, EDITOR_MIN_HEIGHT)
        except Exception:
            pass
        try:
            self.transient(app.root)
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.cancel)

        self._build_layout()
        self.refresh_list(select_index=-1)
        try:
            self.update_idletasks()
            self.grab_set()
        except Exception:
            pass

    # ---------- 界面搭建 ----------
    def _build_layout(self):
        left = ttk.Frame(self, padding=EDITOR_PANE_PADDING)
        left.pack(side="left", fill="both", expand=True)

        list_frame = ttk.Frame(left)
        list_frame.pack(fill="both", expand=True)
        list_frame.grid_rowconfigure(0, weight=1)
        list_frame.grid_columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(
            list_frame,
            columns=[column[0] for column in EDITOR_COLUMNS],
            show="headings",
            selectmode="browse",
        )
        for column_id, title, width, minwidth, stretch, anchor in EDITOR_COLUMNS:
            self.tree.heading(column_id, text=title)
            self.tree.column(
                column_id,
                width=width,
                minwidth=minwidth,
                stretch=stretch,
                anchor=anchor,
            )
        y_scrollbar = ttk.Scrollbar(
            list_frame, orient="vertical", command=self.tree.yview
        )
        self.tree_scrollbar = y_scrollbar
        x_scrollbar = ttk.Scrollbar(
            list_frame, orient="horizontal", command=self.tree.xview
        )
        self.tree.configure(
            yscrollcommand=y_scrollbar.set, xscrollcommand=x_scrollbar.set
        )
        self.tree.grid(row=0, column=0, sticky="nsew")
        y_scrollbar.grid(row=0, column=1, sticky="ns")
        x_scrollbar.grid(row=1, column=0, sticky="ew")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self._configure_columns()
        self._configure_row_tags()

        add_row = ttk.Frame(left)
        add_row.pack(fill="x", pady=(6, 2))
        self.new_type_var = tk.StringVar(
            master=self, value=display.STEP_TYPE_LABELS["click"]
        )
        self.new_type_combo = ttk.Combobox(
            add_row,
            textvariable=self.new_type_var,
            values=[display.STEP_TYPE_LABELS[t] for t in model.STEP_TYPES],
            state="readonly",
            width=16,
        )
        self.new_type_combo.pack(side="left")
        self.add_button = ttk.Button(
            add_row,
            text="新增",
            width=8,
            style="Quiet.TButton",
            command=lambda: self._safe(self.add_step),
        )
        self.add_button.pack(side="left", padx=(6, 0))

        edit_row = ttk.Frame(left)
        edit_row.pack(fill="x", pady=2)
        self.copy_button = ttk.Button(
            edit_row,
            text="复制",
            width=7,
            style="Quiet.TButton",
            command=lambda: self._safe(self.duplicate_selected),
        )
        self.delete_button = ttk.Button(
            edit_row,
            text="删除",
            width=7,
            style="Quiet.TButton",
            command=lambda: self._safe(self.delete_selected),
        )
        self.up_button = ttk.Button(
            edit_row,
            text="上移",
            width=7,
            style="Quiet.TButton",
            command=lambda: self._safe(self.move_selected, -1),
        )
        self.down_button = ttk.Button(
            edit_row,
            text="下移",
            width=7,
            style="Quiet.TButton",
            command=lambda: self._safe(self.move_selected, 1),
        )
        self.toggle_button = ttk.Button(
            edit_row,
            text="启用/禁用",
            width=9,
            style="Quiet.TButton",
            command=lambda: self._safe(self.toggle_enabled),
        )
        for button in (
            self.copy_button,
            self.delete_button,
            self.up_button,
            self.down_button,
            self.toggle_button,
        ):
            button.pack(side="left", padx=(0, 3))

        convert_row = ttk.Frame(left)
        convert_row.pack(fill="x", pady=2)
        self.convert_button = ttk.Button(
            convert_row,
            text="一键转等待区域",
            style="Quiet.TButton",
            command=lambda: self._safe(self.convert_long_delay_to_wait),
        )
        self.convert_button.pack(side="left")
        self.debug_play_button = ttk.Button(
            convert_row,
            text="从选中步骤开始回放",
            style="Quiet.TButton",
            command=lambda: self._safe(self.start_debug_playback),
        )
        self.debug_play_button.pack(side="left", padx=(6, 0))

        bottom_row = ttk.Frame(left)
        bottom_row.pack(fill="x", pady=(8, 0))
        self.confirm_button = ttk.Button(
            bottom_row,
            text="确定",
            width=10,
            style="Primary.TButton",
            command=lambda: self._safe(self.confirm),
        )
        self.confirm_button.pack(side="left")
        self.cancel_button = ttk.Button(
            bottom_row,
            text="取消",
            width=10,
            style="Quiet.TButton",
            command=lambda: self._safe(self.cancel),
        )
        self.cancel_button.pack(side="left", padx=(8, 0))

        self.right_frame = ttk.Frame(self, padding=EDITOR_PANE_PADDING)
        self.right_frame.pack(side="left", fill="both", expand=True)
        self.header_var = tk.StringVar(master=self, value="请选择左侧步骤")
        self.header_label = ttk.Label(
            self.right_frame, textvariable=self.header_var, anchor="w"
        )
        self.header_label.pack(fill="x", pady=(0, 6))
        self.form_frame = ttk.Frame(self.right_frame)
        self.form_frame.pack(fill="both", expand=True)
        # 标签列用 grid minsize 而不是固定字符宽度，大字号下不会被截断
        self.form_frame.grid_columnconfigure(0, minsize=EDITOR_FORM_LABEL_MIN_WIDTH)
        bottom_right = ttk.Frame(self.right_frame)
        bottom_right.pack(fill="x", pady=(6, 0))
        self.apply_button = ttk.Button(
            bottom_right,
            text="应用修改",
            width=12,
            style="Primary.TButton",
            command=lambda: self._safe(self.apply_form),
        )
        self.apply_button.pack(side="left")

    def _configure_columns(self):
        """列宽随字号缩放，保证大字号下类型等列的文字完整。"""
        scale = model.ui_font_scale(self.app.config)
        for column_id, _title, width, minwidth, _stretch, _anchor in EDITOR_COLUMNS:
            self.tree.column(
                column_id,
                width=int(round(width * scale)),
                minwidth=int(round(minwidth * scale)),
            )

    def _configure_row_tags(self):
        """按当前调色板重配行标签。

        Tk 的标签优先级是先配置的更高，所以按"禁用 → 长等待 → 斑马纹"的顺序配置，
        让长等待行整行标黄压过斑马纹底色。
        """
        colors = theme.palette(model.ui_theme(self.app.config))
        self.tree.tag_configure("disabled", foreground=colors["row_disabled_text"])
        self.tree.tag_configure("long_delay", background=colors["row_long_delay"])
        self.tree.tag_configure("zebra", background=colors["row_odd"])

    def _content_size_floor(self):
        """窗口内容所需的最小 (宽, 高)：列表按列最小宽度估算，表单按自然宽度，高度取自然高度。"""
        scale = model.ui_font_scale(self.app.config)
        columns_width = sum(
            int(round(minwidth * scale))
            for _column_id, _title, _width, minwidth, _stretch, _anchor in EDITOR_COLUMNS
        )
        try:
            self.update_idletasks()
            chrome_width = (
                int(self.tree_scrollbar.winfo_reqwidth())
                + 2 * EDITOR_PANE_PADDING
            )
            right_width = int(self.right_frame.winfo_reqwidth())
            needed_height = int(self.winfo_reqheight())
        except Exception:
            return 0, 0
        return columns_width + chrome_width + right_width, needed_height

    def _ensure_window_fits(self):
        """内容所需尺寸超过当前窗口时放大窗口（只放大不缩小），避免长表单或大字号下控件被裁切。"""
        needed_width, needed_height = self._content_size_floor()
        if needed_width <= self._window_width and needed_height <= self._window_height:
            return
        width = self._window_width = max(self._window_width, needed_width)
        height = self._window_height = max(self._window_height, needed_height)
        try:
            screen_width, screen_height = winapi.get_screen_size()
            width = min(width, int(screen_width))
            height = min(height, int(screen_height))
        except Exception:
            pass
        geometry = "%dx%d" % (width, height)
        if self.winfo_ismapped():
            try:
                match = _GEOMETRY_RE.match(self.geometry())
            except Exception:
                match = None
            if match and (match.group(3) or match.group(4)):
                x, y = _clamped_position(
                    match.group(3) or 0, match.group(4) or 0, width, height
                )
                geometry = "%dx%d+%d+%d" % (width, height, x, y)
        try:
            self.geometry(geometry)
        except Exception:
            pass

    def _safe(self, func, *args):
        try:
            return func(*args)
        except Exception:
            return None

    # ---------- 列表与表单 ----------
    def _format_step(self, index, step):
        return display.format_step_line(index, step)

    def _row_values(self, index, step):
        """Treeview 行内容：序号 / 类型 / 摘要 / 延时 / 启用。"""
        cells = display.format_step_cells(index, step)
        return (
            cells["index"],
            cells["type"],
            cells["summary"],
            display.format_number(cells["delay_ms"]),
            "✓" if cells["enabled"] else "✗",
        )

    def _row_tags(self, index, step):
        tags = []
        if index % 2 == 1:
            tags.append("zebra")
        if model.get_delay_ms(step) > _LONG_DELAY_MS:
            tags.append("long_delay")
        if not model.is_enabled(step):
            tags.append("disabled")
        return tuple(tags)

    def _destroy_form_children(self):
        for child in list(self.form_frame.winfo_children()):
            # 登记在主题里的经典控件先注销，避免主题持有失效引用
            theme.untrack(child)
            try:
                child.destroy()
            except Exception:
                pass

    def refresh_list(self, select_index=None):
        self._stop_test()
        if select_index is None:
            select_index = self.selected_index
        try:
            self._configure_columns()
            self._configure_row_tags()
            children = self.tree.get_children()
            if children:
                self.tree.delete(*children)
        except Exception:
            return
        for index, step in enumerate(self.steps):
            try:
                self.tree.insert(
                    "",
                    "end",
                    iid=str(index),
                    values=self._row_values(index, step),
                    tags=self._row_tags(index, step),
                )
            except Exception:
                pass
        if isinstance(select_index, int) and 0 <= select_index < len(self.steps):
            self.selected_index = select_index
            try:
                self.tree.selection_set(str(select_index))
                self.tree.focus(str(select_index))
                self.tree.see(str(select_index))
            except Exception:
                pass
            self._load_form(select_index)
        else:
            self.selected_index = -1
            self._clear_form()
        self._update_buttons()

    def select_step(self, index):
        self._stop_test()
        if not isinstance(index, int) or index < 0 or index >= len(self.steps):
            self.selected_index = -1
            try:
                self.tree.selection_remove(*self.tree.selection())
            except Exception:
                pass
            self._clear_form()
            self._update_buttons()
            return
        self.selected_index = index
        try:
            self.tree.selection_set(str(index))
            self.tree.focus(str(index))
            self.tree.see(str(index))
        except Exception:
            pass
        self._load_form(index)
        self._update_buttons()

    def _on_tree_select(self, event=None):
        try:
            selection = self.tree.selection()
        except Exception:
            return
        if not selection:
            return
        try:
            index = int(selection[0])
        except (TypeError, ValueError):
            return
        if index == self.selected_index:
            return
        self.select_step(index)

    def _update_buttons(self):
        has_selection = 0 <= self.selected_index < len(self.steps)
        state = "normal" if has_selection else "disabled"
        for button in (
            self.copy_button,
            self.delete_button,
            self.up_button,
            self.down_button,
            self.toggle_button,
            self.debug_play_button,
            self.apply_button,
        ):
            try:
                button.config(state=state)
            except Exception:
                pass
        convert_state = "disabled"
        if has_selection:
            step = self.steps[self.selected_index]
            if model.get_delay_ms(step) > _LONG_DELAY_MS:
                convert_state = "normal"
        try:
            self.convert_button.config(state=convert_state)
        except Exception:
            pass

    def _clear_form(self):
        self._destroy_form_children()
        self.field_vars = {}
        self.enabled_var = None
        self.click_current_var = None
        self._click_coord_entries = []
        self.test_button = None
        self.pick_region_button = None
        self.test_canvas = None
        self._test_cells = []
        self._form_baseline = None
        self._form_step_type = None
        self._baseline_label_var = None
        try:
            self.test_result_var.set("")
        except Exception:
            pass
        try:
            self.header_var.set("请选择左侧步骤")
        except Exception:
            pass
        self._ensure_window_fits()

    def _make_entry_row(self, row, label, var, width=14, state="normal"):
        ttk.Label(self.form_frame, text=label, anchor="w").grid(
            row=row, column=0, sticky="w", padx=(0, 6), pady=2
        )
        entry = ttk.Entry(
            self.form_frame, textvariable=var, width=width, state=state
        )
        entry.grid(row=row, column=1, sticky="w", pady=2)
        return entry

    def _make_combo_row(self, row, label, var, values, width=12):
        ttk.Label(self.form_frame, text=label, anchor="w").grid(
            row=row, column=0, sticky="w", padx=(0, 6), pady=2
        )
        combo = ttk.Combobox(
            self.form_frame,
            textvariable=var,
            values=list(values),
            state="readonly",
            width=width,
        )
        combo.grid(row=row, column=1, sticky="w", pady=2)
        return combo

    def _load_form(self, index):
        self._stop_test()
        self._destroy_form_children()
        self.field_vars = {}
        self.enabled_var = None
        self.click_current_var = None
        self._click_coord_entries = []
        self.test_button = None
        self.pick_region_button = None
        self.test_canvas = None
        self._test_cells = []
        self._form_baseline = None
        self._baseline_label_var = None
        try:
            self.test_result_var.set("")
        except Exception:
            pass

        if not (0 <= index < len(self.steps)):
            self._form_step_type = None
            try:
                self.header_var.set("请选择左侧步骤")
            except Exception:
                pass
            return

        step = self.steps[index]
        step_type = step.get("type", "")
        self._form_step_type = step_type
        try:
            self.header_var.set(
                "第 %d 步：%s" % (index + 1, display.step_type_label(step_type))
            )
        except Exception:
            pass

        master = self
        row = 0

        def add_var(name, value=""):
            var = tk.StringVar(master=master, value=str(value))
            self.field_vars[name] = var
            return var

        if step_type == "mouse_move":
            x_var = add_var("x", display.format_number(step.get("x", 0)))
            y_var = add_var("y", display.format_number(step.get("y", 0)))
            self._make_entry_row(row, "X 坐标", x_var)
            row += 1
            self._make_entry_row(row, "Y 坐标", y_var)
            row += 1
            self.pick_coordinate_button = ttk.Button(
                self.form_frame,
                text="拾取坐标",
                style="Quiet.TButton",
                command=lambda: self._safe(self.pick_coordinate, "point"),
            )
            self.pick_coordinate_button.grid(
                row=row, column=0, columnspan=2, sticky="w", pady=4
            )
            row += 1

        elif step_type == "click":
            current = "x" not in step or "y" not in step
            self.click_current_var = tk.BooleanVar(master=master, value=current)
            ttk.Checkbutton(
                self.form_frame,
                text="在当前位置点击",
                variable=self.click_current_var,
                command=self._update_click_current_state,
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1
            x_value = (
                display.format_number(step.get("x")) if "x" in step else ""
            )
            y_value = (
                display.format_number(step.get("y")) if "y" in step else ""
            )
            x_var = add_var("x", x_value)
            y_var = add_var("y", y_value)
            entry_x = self._make_entry_row(
                row, "X 坐标", x_var, state="disabled" if current else "normal"
            )
            row += 1
            entry_y = self._make_entry_row(
                row, "Y 坐标", y_var, state="disabled" if current else "normal"
            )
            row += 1
            self._click_coord_entries = [entry_x, entry_y]
            button_var = add_var(
                "button",
                _combo_display_label(
                    step.get("button", "left"),
                    display.button_label,
                    display.button_from_label,
                    "left",
                ),
            )
            self._make_combo_row(
                row,
                "鼠标按键",
                button_var,
                [display.button_label(b) for b in ("left", "right", "middle")],
            )
            row += 1
            count_var = add_var(
                "count",
                _combo_display_label(
                    step.get("count", 1),
                    display.click_count_label,
                    display.click_count_from_label,
                    1,
                ),
            )
            self._make_combo_row(
                row,
                "点击方式",
                count_var,
                [display.click_count_label(1), display.click_count_label(2)],
            )
            row += 1
            self.pick_coordinate_button = ttk.Button(
                self.form_frame,
                text="拾取坐标",
                style="Quiet.TButton",
                command=lambda: self._safe(self.pick_coordinate, "point"),
            )
            self.pick_coordinate_button.grid(
                row=row, column=0, columnspan=2, sticky="w", pady=4
            )
            row += 1

        elif step_type == "drag":
            x_var = add_var("x", display.format_number(step.get("x", 0)))
            y_var = add_var("y", display.format_number(step.get("y", 0)))
            self._make_entry_row(row, "起点 X 坐标", x_var)
            row += 1
            self._make_entry_row(row, "起点 Y 坐标", y_var)
            row += 1
            pick_start = ttk.Button(
                self.form_frame,
                text="拾取起点",
                style="Quiet.TButton",
                command=lambda: self._safe(self.pick_coordinate, "start"),
            )
            pick_start.grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1
            to_x_var = add_var("to_x", display.format_number(step.get("to_x", 0)))
            to_y_var = add_var("to_y", display.format_number(step.get("to_y", 0)))
            self._make_entry_row(row, "终点 X 坐标", to_x_var)
            row += 1
            self._make_entry_row(row, "终点 Y 坐标", to_y_var)
            row += 1
            pick_end = ttk.Button(
                self.form_frame,
                text="拾取终点",
                style="Quiet.TButton",
                command=lambda: self._safe(self.pick_coordinate, "end"),
            )
            pick_end.grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1
            button_var = add_var(
                "button",
                _combo_display_label(
                    step.get("button", "left"),
                    display.button_label,
                    display.button_from_label,
                    "left",
                ),
            )
            self._make_combo_row(
                row,
                "鼠标按键",
                button_var,
                [display.button_label(b) for b in ("left", "right", "middle")],
            )
            row += 1
            duration_var = add_var(
                "duration_ms", display.format_number(step.get("duration_ms", 300))
            )
            self._make_entry_row(row, "拖拽时长（毫秒）", duration_var)
            row += 1

        elif step_type == "scroll":
            dy_var = add_var("dy", display.format_number(step.get("dy", 1)))
            self._make_entry_row(row, "滚动格数（正数向上）", dy_var)
            row += 1

        elif step_type == "key":
            keys_var = add_var("keys", step.get("keys", "enter"))
            self._make_entry_row(
                row, "按键组合（如 ctrl+c、enter、down）", keys_var, width=24
            )
            row += 1
            action_var = add_var(
                "action",
                _combo_display_label(
                    step.get("action", "press"),
                    display.action_label,
                    display.action_from_label,
                    "press",
                ),
            )
            self._make_combo_row(
                row,
                "按键方式",
                action_var,
                [display.action_label(a) for a in ("press", "down", "up")],
            )
            row += 1

        elif step_type == "text":
            text_var = add_var("text", step.get("text", ""))
            self._make_entry_row(row, "要输入的文字", text_var, width=34)
            row += 1

        elif step_type == "sleep":
            ms_var = add_var("ms", display.format_number(step.get("ms", 100)))
            self._make_entry_row(row, "等待时间（毫秒）", ms_var)
            row += 1

        elif step_type == "wait_region":
            region = step.get("region") if isinstance(step.get("region"), dict) else {}
            params = model.wait_params(step)
            for key, label, default in (
                ("x", "区域左上角 X", region.get("x", 0)),
                ("y", "区域左上角 Y", region.get("y", 0)),
                ("w", "区域宽度", region.get("w", 40)),
                ("h", "区域高度", region.get("h", 40)),
            ):
                var = add_var(key, display.format_number(default))
                self._make_entry_row(row, label, var)
                row += 1
            mode_var = add_var(
                "mode",
                _combo_display_label(
                    params["mode"],
                    display.mode_label,
                    display.mode_from_label,
                    "match",
                ),
            )
            self._make_combo_row(
                row,
                "等待模式",
                mode_var,
                [display.mode_label(m) for m in ("match", "not_match")],
            )
            row += 1
            tolerance_var = add_var("tolerance", display.format_number(params["tolerance"]))
            self._make_entry_row(row, "颜色容差（0～255）", tolerance_var)
            row += 1
            ratio_var = add_var(
                "min_match_ratio", display.format_number(params["min_match_ratio"])
            )
            self._make_entry_row(row, "最低匹配比例（0～1）", ratio_var)
            row += 1
            stable_var = add_var("stable_hits", display.format_number(params["stable_hits"]))
            self._make_entry_row(row, "连续命中次数", stable_var)
            row += 1
            poll_var = add_var("poll_ms", display.format_number(params["poll_ms"]))
            self._make_entry_row(row, "轮询间隔（毫秒）", poll_var)
            row += 1
            timeout_var = add_var("timeout_ms", display.format_number(params["timeout_ms"]))
            self._make_entry_row(row, "超时时间（毫秒）", timeout_var)
            row += 1
            on_timeout_var = add_var(
                "on_timeout",
                _combo_display_label(
                    params["on_timeout"],
                    display.on_timeout_label,
                    display.on_timeout_from_label,
                    "fail",
                ),
            )
            self._make_combo_row(
                row,
                "超时处理",
                on_timeout_var,
                [display.on_timeout_label(v) for v in ("fail", "continue")],
            )
            row += 1

            baseline = step.get("baseline")
            self._form_baseline = copy.deepcopy(baseline) if baseline is not None else None
            self._baseline_label_var = tk.StringVar(master=master, value="")
            ttk.Label(
                self.form_frame,
                textvariable=self._baseline_label_var,
                anchor="w",
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            self._update_baseline_label()
            row += 1

            button_frame = ttk.Frame(self.form_frame)
            button_frame.grid(row=row, column=0, columnspan=2, sticky="w", pady=4)
            self.pick_region_button = ttk.Button(
                button_frame,
                text="拾取区域",
                style="Quiet.TButton",
                command=lambda: self._safe(self._pick_region_for_form),
            )
            self.pick_region_button.pack(side="left")
            self.test_button = ttk.Button(
                button_frame,
                text="测试",
                style="Quiet.TButton",
                command=lambda: self._safe(self.start_or_stop_test),
            )
            self.test_button.pack(side="left", padx=(6, 0))
            row += 1

            ttk.Label(
                self.form_frame, textvariable=self.test_result_var, anchor="w"
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1

            colors = theme.palette(model.ui_theme(self.app.config))
            self.test_canvas = tk.Canvas(
                self.form_frame,
                width=5 * 18 + 4,
                height=5 * 18 + 4,
                highlightthickness=0,
                bg=colors["canvas_bg"],
            )
            # 经典控件不随 ttk 样式换肤，登记后由主题统一配色
            theme.track(self.test_canvas, "canvas")
            self.test_canvas.grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            self._test_cells = []
            for grid_row in range(5):
                for grid_col in range(5):
                    x0 = grid_col * 18 + 3
                    y0 = grid_row * 18 + 3
                    cell = self.test_canvas.create_rectangle(
                        x0,
                        y0,
                        x0 + 16,
                        y0 + 16,
                        fill=colors["panel_alt"],
                        outline=colors["border"],
                    )
                    self._test_cells.append(cell)
            row += 1

        else:
            ttk.Label(
                self.form_frame, text="未知步骤类型：%s" % step_type, anchor="w"
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1

        # 通用字段
        comment_var = add_var("comment", step.get("comment", ""))
        self._make_entry_row(row, "备注", comment_var, width=30)
        row += 1
        delay_var = add_var("delay_ms", display.format_number(step.get("delay_ms", 0)))
        self._make_entry_row(row, "执行前等待（毫秒）", delay_var)
        row += 1
        self.enabled_var = tk.BooleanVar(master=master, value=model.is_enabled(step))
        ttk.Checkbutton(
            self.form_frame, text="启用此步骤", variable=self.enabled_var
        ).grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
        row += 1
        self._ensure_window_fits()

    def _update_click_current_state(self):
        if self.click_current_var is None:
            return
        state = "disabled" if self.click_current_var.get() else "normal"
        for entry in self._click_coord_entries:
            try:
                entry.config(state=state)
            except Exception:
                pass

    def _update_baseline_label(self):
        if self._baseline_label_var is None:
            return
        if self._form_baseline is not None:
            self._baseline_label_var.set("基准颜色：已采集（5×5，重新拾取可更新）")
        else:
            self._baseline_label_var.set("基准颜色：未采集（请点“拾取区域”）")

    def _get_str(self, name, default=""):
        var = self.field_vars.get(name)
        if var is None:
            return default
        try:
            return str(var.get())
        except Exception:
            return default

    def _read_int(self, name, label=None):
        raw = self._get_str(name).strip()
        if not _INT_RE.match(raw):
            raise ValueError("%s 必须是整数" % (label or name))
        return int(raw)

    def _read_number(self, name, label=None):
        raw = self._get_str(name).strip()
        if not _NUMBER_RE.match(raw):
            raise ValueError("%s 必须是数字" % (label or name))
        if "." in raw:
            return float(raw)
        return int(raw)

    # ---------- 编辑操作 ----------
    def apply_form(self):
        index = self.selected_index
        if not (isinstance(index, int) and 0 <= index < len(self.steps)):
            return False
        step_type = self._form_step_type or self.steps[index].get("type")
        try:
            candidate = {"type": step_type}
            if step_type == "mouse_move":
                candidate["x"] = self._read_int("x", "X 坐标")
                candidate["y"] = self._read_int("y", "Y 坐标")
            elif step_type == "click":
                candidate["button"] = _parse_choice_label(
                    self._get_str("button", "左键"),
                    "左键",
                    display.button_from_label,
                    "鼠标按键",
                )
                candidate["count"] = _parse_choice_label(
                    self._get_str("count", "单击"),
                    "单击",
                    display.click_count_from_label,
                    "点击方式",
                )
                current = bool(self.click_current_var.get()) if self.click_current_var is not None else False
                if not current:
                    candidate["x"] = self._read_int("x", "X 坐标")
                    candidate["y"] = self._read_int("y", "Y 坐标")
            elif step_type == "drag":
                for name, label in (
                    ("x", "起点 X 坐标"),
                    ("y", "起点 Y 坐标"),
                    ("to_x", "终点 X 坐标"),
                    ("to_y", "终点 Y 坐标"),
                ):
                    candidate[name] = self._read_int(name, label)
                candidate["button"] = _parse_choice_label(
                    self._get_str("button", "左键"),
                    "左键",
                    display.button_from_label,
                    "鼠标按键",
                )
                candidate["duration_ms"] = self._read_number("duration_ms", "拖拽时长")
            elif step_type == "scroll":
                candidate["dy"] = self._read_int("dy", "滚动格数")
            elif step_type == "key":
                candidate["keys"] = self._get_str("keys").strip()
                candidate["action"] = _parse_choice_label(
                    self._get_str("action", "按下"),
                    "按下",
                    display.action_from_label,
                    "按键方式",
                )
            elif step_type == "text":
                candidate["text"] = self._get_str("text")
            elif step_type == "sleep":
                candidate["ms"] = self._read_number("ms", "等待时间")
            elif step_type == "wait_region":
                candidate["region"] = {
                    "x": self._read_int("x", "区域左上角 X"),
                    "y": self._read_int("y", "区域左上角 Y"),
                    "w": self._read_int("w", "区域宽度"),
                    "h": self._read_int("h", "区域高度"),
                }
                candidate["mode"] = _parse_choice_label(
                    self._get_str("mode", "匹配基准"),
                    "匹配基准",
                    display.mode_from_label,
                    "等待模式",
                )
                candidate["baseline"] = copy.deepcopy(self._form_baseline)
                candidate["tolerance"] = self._read_int("tolerance", "颜色容差")
                candidate["min_match_ratio"] = self._read_number(
                    "min_match_ratio", "最低匹配比例"
                )
                candidate["stable_hits"] = self._read_int("stable_hits", "连续命中次数")
                candidate["poll_ms"] = self._read_int("poll_ms", "轮询间隔")
                candidate["timeout_ms"] = self._read_number("timeout_ms", "超时时间")
                candidate["on_timeout"] = _parse_choice_label(
                    self._get_str("on_timeout", "超时后停止"),
                    "超时后停止",
                    display.on_timeout_from_label,
                    "超时处理",
                )
            else:
                return False

            comment = self._get_str("comment")
            if comment:
                candidate["comment"] = comment
            delay_raw = self._get_str("delay_ms", "0").strip()
            if delay_raw == "":
                delay_value = 0
            else:
                if not _NUMBER_RE.match(delay_raw):
                    raise ValueError("执行前等待 必须是数字")
                delay_value = float(delay_raw) if "." in delay_raw else int(delay_raw)
            if delay_value:
                candidate["delay_ms"] = delay_value
            enabled = bool(self.enabled_var.get()) if self.enabled_var is not None else True
            if not enabled:
                candidate["enabled"] = False
        except ValueError as exc:
            try:
                messagebox.showerror("字段错误", str(exc))
            except Exception:
                pass
            return False

        errors = model.validate_step(candidate)
        if errors:
            try:
                messagebox.showerror("字段错误", "\n".join(errors))
            except Exception:
                pass
            return False

        self.steps[index] = candidate
        self.refresh_list(select_index=index)
        return True

    def add_step(self, step_type=None):
        if step_type is None:
            try:
                step_type = self.new_type_var.get()
            except Exception:
                step_type = ""
        # 界面下拉框存中文显示名，也兼容直接传英文标识
        step_type = display.step_type_from_label(str(step_type or "").strip())
        if step_type is None:
            return
        has_selection = 0 <= self.selected_index < len(self.steps)
        if step_type == "wait_region":
            if has_selection:
                if not self.apply_form():
                    return
            has_selection = 0 <= self.selected_index < len(self.steps)
            insert_at = self.selected_index + 1 if has_selection else len(self.steps)
            picked = self._pick_region_with_hide()
            if picked is None:
                return
            region, baseline = picked
            try:
                step = model.make_wait_region_step(region, baseline, "match", "")
            except Exception:
                return
            self.steps.insert(insert_at, step)
            self.refresh_list(insert_at)
            return
        try:
            step = model.default_step(step_type)
        except ValueError:
            return
        insert_at = self.selected_index + 1 if has_selection else len(self.steps)
        self.steps.insert(insert_at, step)
        self.refresh_list(insert_at)

    def delete_selected(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        self._stop_test()
        del self.steps[index]
        new_index = index if index < len(self.steps) else len(self.steps) - 1
        self.refresh_list(new_index)

    def duplicate_selected(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        self._stop_test()
        duplicate = copy.deepcopy(self.steps[index])
        self.steps.insert(index + 1, duplicate)
        self.refresh_list(index + 1)

    def move_selected(self, delta):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        new_index = index + int(delta)
        if new_index < 0 or new_index >= len(self.steps):
            return
        self._stop_test()
        self.steps[index], self.steps[new_index] = (
            self.steps[new_index],
            self.steps[index],
        )
        self.refresh_list(new_index)

    def toggle_enabled(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        step = self.steps[index]
        if model.is_enabled(step):
            step["enabled"] = False
        else:
            step.pop("enabled", None)
        self.refresh_list(index)

    def convert_long_delay_to_wait(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        if model.get_delay_ms(self.steps[index]) <= _LONG_DELAY_MS:
            return
        if not self.apply_form():
            return
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        step = self.steps[index]
        if model.get_delay_ms(step) <= _LONG_DELAY_MS:
            return
        picked = self._pick_region_with_hide()
        if picked is None:
            return
        region, baseline = picked
        try:
            wait_step = model.make_wait_region_step(region, baseline, "match", "")
        except Exception:
            return
        step.pop("delay_ms", None)
        self.steps.insert(index, wait_step)
        self.refresh_list(index)

    # ---------- 坐标与区域拾取 ----------
    def pick_coordinate(self, target="point"):
        try:
            index = self.selected_index
            if not (isinstance(index, int) and 0 <= index < len(self.steps)):
                return
            step_type = self.steps[index].get("type")
            if step_type not in ("mouse_move", "click", "drag"):
                return
            # 表单尚未载入当前步骤时先重建，避免读到别的步骤的控件
            if self._form_step_type != step_type or not self.field_vars:
                self._load_form(index)
            if step_type == "drag" and target in ("end", "to", "to_x", "to_y"):
                field_names = ("to_x", "to_y")
            else:
                field_names = ("x", "y")
            self._stop_test()
            try:
                self.withdraw()
            except Exception:
                pass
            point = None
            try:
                point = pick_point(self.app.root)
            except Exception:
                point = None
            finally:
                try:
                    self.deiconify()
                    self.lift()
                    self.grab_set()
                except Exception:
                    pass
            if point is None:
                return
            cursor_x, cursor_y = int(point[0]), int(point[1])
            if step_type == "click" and self.click_current_var is not None:
                self.click_current_var.set(False)
                self._update_click_current_state()
            for name, value in zip(field_names, (cursor_x, cursor_y)):
                var = self.field_vars.get(name)
                if var is not None:
                    var.set(str(value))
        except Exception:
            pass

    def _pick_region_with_hide(self):
        self._stop_test()
        try:
            self.withdraw()
        except Exception:
            pass
        result = None
        try:
            result = pick_region(self.app.root)
        except Exception:
            result = None
        finally:
            try:
                self.deiconify()
                self.lift()
                self.grab_set()
            except Exception:
                pass
        return result

    def _pick_region_for_form(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        if self.steps[index].get("type") != "wait_region":
            return
        self._stop_test()
        picked = self._pick_region_with_hide()
        if picked is None:
            return
        region, baseline = picked
        self._form_baseline = copy.deepcopy(baseline)
        for key in ("x", "y", "w", "h"):
            var = self.field_vars.get(key)
            if var is not None:
                try:
                    var.set(str(region.get(key, 0)))
                except Exception:
                    pass
        self._update_baseline_label()

    # ---------- 测试按钮 ----------
    def start_or_stop_test(self):
        if self._test_running:
            self._stop_test()
            return
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        if self.steps[index].get("type") != "wait_region":
            return
        if not self.apply_form():
            return
        if self.test_button is None or self.test_canvas is None:
            return
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        step = self.steps[index]
        if not isinstance(step.get("region"), dict) or step.get("baseline") is None:
            return
        params = model.wait_params(step)
        try:
            self._test_poll_ms = max(50, int(params.get("poll_ms", 100)))
        except Exception:
            self._test_poll_ms = 100
        self._test_running = True
        try:
            self.test_button.config(text="停止测试")
        except Exception:
            pass
        self._run_test_tick()

    def _run_test_tick(self):
        if not self._test_running:
            return
        self._test_job = None
        try:
            index = self.selected_index
            if not (0 <= index < len(self.steps)):
                self._stop_test()
                return
            step = self.steps[index]
            if step.get("type") != "wait_region" or not isinstance(step.get("region"), dict):
                self._stop_test()
                return
            params = model.wait_params(step)
            evaluation = vision.evaluate_region(
                step["region"],
                step.get("baseline"),
                params["tolerance"],
                params["min_match_ratio"],
            )
            self.test_result_var.set(
                "匹配 %d/25 = %.1f%%（%s）"
                % (
                    evaluation.hit_count,
                    evaluation.ratio * 100.0,
                    "匹配基准" if evaluation.matches_baseline else "不匹配基准",
                )
            )
            self._draw_test_cells(evaluation.hits)
        except Exception:
            pass
        if self._test_running:
            try:
                self._test_job = self.after(self._test_poll_ms, self._run_test_tick)
            except Exception:
                self._test_job = None

    def _draw_test_cells(self, hits):
        canvas = self.test_canvas
        if canvas is None:
            return
        colors = theme.palette(model.ui_theme(self.app.config))
        for index, hit in enumerate(list(hits)[:25]):
            if index < len(self._test_cells):
                try:
                    canvas.itemconfig(
                        self._test_cells[index],
                        fill=colors["hit"] if hit else colors["miss"],
                    )
                except Exception:
                    pass

    def _stop_test(self):
        self._test_running = False
        job = self._test_job
        self._test_job = None
        if job is not None:
            try:
                self.after_cancel(job)
            except Exception:
                pass
        button = getattr(self, "test_button", None)
        if button is not None:
            try:
                button.config(text="测试")
            except Exception:
                pass

    # ---------- 调试回放 ----------
    def _restore_editor_window(self):
        if self._closed:
            return
        try:
            self.deiconify()
        except Exception:
            pass
        try:
            self.lift()
        except Exception:
            pass
        try:
            self.grab_set()
        except Exception:
            pass

    def _on_debug_done(self, result):
        self._restore_editor_window()

    def start_debug_playback(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        if not self.apply_form():
            return
        index = self.selected_index
        self._stop_test()
        try:
            self.withdraw()
        except Exception:
            pass
        started = False
        try:
            started = bool(
                self.app.start_playback(
                    flow=copy.deepcopy(self.flow),
                    start_index=index,
                    hide_main=True,
                    on_finished=self._on_debug_done,
                )
            )
        except Exception:
            started = False
        if not started:
            self._restore_editor_window()

    # ---------- 确定 / 取消 ----------
    def confirm(self):
        if 0 <= self.selected_index < len(self.steps):
            if not self.apply_form():
                return
        if self.on_apply is not None:
            try:
                self.on_apply(copy.deepcopy(self.flow))
            except Exception:
                pass
        self._close_window()

    def cancel(self):
        self._close_window()

    def _close_window(self):
        if self._closed:
            return
        self._closed = True
        self._stop_test()
        theme.untrack(self.test_canvas)
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
        if self.on_close is not None:
            try:
                self.on_close()
            except Exception:
                pass


class HelpWindow(tk.Toplevel):
    """内置使用说明窗口：只读文本 + 关闭按钮，Esc 或关闭按钮退出。"""

    def __init__(self, app, on_close=None):
        super().__init__(app.root)
        self.app = app
        self.on_close = on_close
        self._closed = False
        self.title(appmeta.help_title())
        try:
            self.geometry("780x640")
        except Exception:
            pass
        try:
            self.transient(app.root)
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", self._on_escape)

        bottom = ttk.Frame(self, padding=8)
        bottom.pack(side="bottom", fill="x")
        self.close_button = ttk.Button(
            bottom, text="关闭", width=10, command=self.close
        )
        self.close_button.pack(side="right")

        text_frame = ttk.Frame(self, padding=8)
        text_frame.pack(side="top", fill="both", expand=True)
        self.text = tk.Text(text_frame, wrap="word", state="disabled")
        theme.track(self.text, "text")
        # 重新应用主题，让刚登记的 Text 立即套用当前配色与字号
        theme.apply_theme(app.root, app._theme_name, app._font_scale)
        scrollbar = ttk.Scrollbar(
            text_frame, orient="vertical", command=self.text.yview
        )
        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        self._configure_tags()
        self._load_content()

        try:
            self.update_idletasks()
            self.grab_set()
        except Exception:
            pass

    def _configure_tags(self):
        try:
            self.text.tag_configure(
                "h1", font="TinyTitle", spacing1=6, spacing3=6
            )
            self.text.tag_configure(
                "h2", font="TinyBold", spacing1=8, spacing3=4
            )
            self.text.tag_configure(
                "h3", font="TinyBold", spacing1=6, spacing3=2
            )
            self.text.tag_configure("code", font="TkFixedFont")
        except Exception:
            pass

    def _load_content(self):
        try:
            markdown_text = help_content.load_manual_text()
            blocks = help_content.parse_manual_blocks(markdown_text)
        except Exception as exc:
            blocks = [("text", "无法加载使用说明：%s" % exc)]
        try:
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
            for kind, line in blocks:
                if kind == "text":
                    self.text.insert("end", line + "\n")
                else:
                    self.text.insert("end", line + "\n", kind)
        except Exception:
            pass
        finally:
            try:
                self.text.configure(state="disabled")
            except Exception:
                pass

    def _on_escape(self, event=None):
        self.close()
        return "break"

    def close(self):
        if self._closed:
            return
        self._closed = True
        theme.untrack(self.text)
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass
        if self.on_close is not None:
            try:
                self.on_close()
            except Exception:
                pass


def main():
    winapi.set_dpi_aware()
    app = MacroApp()
    app.root.mainloop()
