# -*- coding: utf-8 -*-
"""宏工具界面：主窗口、编辑窗口与区域拾取。"""
import copy
import json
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
TITLE_TICK_MS = 200
NEW_STEP_DELAY_MS = 50
TREE_DRAG_THRESHOLD = 5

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


def _reorder_steps(steps, moving_indices, insert_at):
    """把 moving_indices 对应的步骤整体移动到原列表 insert_at 之前（0..len），返回新列表。

    先移除待移动项，再按“原插入点之前被移走的项数”换算移除后的插入位置；
    移动项之间保持原有相对顺序。
    """
    count = len(steps)
    if count == 0:
        return list(steps)
    try:
        target = int(insert_at)
    except (TypeError, ValueError):
        target = count
    target = max(0, min(target, count))
    moving = []
    for value in moving_indices or ():
        try:
            index = int(value)
        except (TypeError, ValueError):
            continue
        if 0 <= index < count and index not in moving:
            moving.append(index)
    moving.sort()
    if not moving:
        return list(steps)
    moving_set = set(moving)
    moving_steps = [steps[i] for i in moving]
    remaining = [step for i, step in enumerate(steps) if i not in moving_set]
    removed_before = sum(1 for i in moving if i < target)
    new_target = max(0, min(target - removed_before, len(remaining)))
    return remaining[:new_target] + moving_steps + remaining[new_target:]


def _signature_normalize(value):
    """签名比较用的数值归一化：100 与 100.0 视为相同。"""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return value
    if isinstance(value, (int, float)):
        number = float(value)
        return int(number) if number.is_integer() else number
    if isinstance(value, dict):
        return {str(key): _signature_normalize(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_signature_normalize(item) for item in value]
    return value


def _canonical_modifiers(value):
    if not isinstance(value, str):
        return ""
    try:
        return winapi.format_modifiers(winapi.parse_modifiers(value))
    except ValueError:
        return value.strip().lower()


def _canonical_keys(value):
    if not isinstance(value, str):
        return value
    try:
        modifiers, vk = winapi.parse_key_combo(value)
    except ValueError:
        return value.strip().lower()
    return winapi.format_key_combo(modifiers, vk) or value.strip().lower()


def _action_signature(step):
    """动作内容签名：忽略等待时间（delay_ms）、启用状态与备注，用于“选中相同动作”。

    按步骤类型补齐默认值后再比较：录制生成的步骤常省略默认字段（如 click 的
    button/count、key 的 action），而编辑表单“应用修改”会把默认值显式写回；
    不归一化会导致改过等待时间或重新应用后的同动作无法被匹配。
    """
    if not isinstance(step, dict):
        return None
    step_type = step.get("type")
    if step_type == "mouse_move":
        payload = {
            "type": "mouse_move",
            "x": step.get("x", 0),
            "y": step.get("y", 0),
        }
    elif step_type == "click":
        payload = {
            "type": "click",
            "button": step.get("button", "left"),
            "count": step.get("count", 1),
            "has_xy": "x" in step and "y" in step,
            "modifiers": _canonical_modifiers(step.get("modifiers", "")),
        }
        if "x" in step and "y" in step:
            payload["x"] = step.get("x")
            payload["y"] = step.get("y")
    elif step_type == "drag":
        payload = {
            "type": "drag",
            "x": step.get("x", 0),
            "y": step.get("y", 0),
            "to_x": step.get("to_x", 0),
            "to_y": step.get("to_y", 0),
            "button": step.get("button", "left"),
            "duration_ms": step.get("duration_ms", 300),
            "modifiers": _canonical_modifiers(step.get("modifiers", "")),
        }
    elif step_type == "scroll":
        payload = {"type": "scroll", "dy": step.get("dy", 1)}
    elif step_type == "key":
        payload = {
            "type": "key",
            "keys": _canonical_keys(step.get("keys", "enter")),
            "action": step.get("action", "press"),
        }
    elif step_type == "text":
        payload = {"type": "text", "text": step.get("text", "文本")}
    elif step_type == "sleep":
        payload = {"type": "sleep", "ms": step.get("ms", 100)}
    elif step_type == "wait_region":
        params = model.wait_params(step)
        payload = {
            "type": "wait_region",
            "region": step.get("region"),
            "mode": params["mode"],
            "baseline": step.get("baseline"),
            "tolerance": params["tolerance"],
            "min_match_ratio": params["min_match_ratio"],
            "stable_hits": params["stable_hits"],
            "poll_ms": params["poll_ms"],
            "timeout_ms": params["timeout_ms"],
            "on_timeout": params["on_timeout"],
        }
    else:
        payload = {
            key: value
            for key, value in step.items()
            if key not in ("delay_ms", "enabled", "comment")
        }
    return json.dumps(
        _signature_normalize(payload), sort_keys=True, ensure_ascii=False
    )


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
        # 任务栏按钮标题读秒：录制/倒计时/回放时刷新主窗口标题，空闲恢复 tiny+
        self._title_job = None
        self._title_phase = "idle"
        self._record_started_at = None
        self._playback_started_at = None
        self._title_text = appmeta.window_title()
        self._main_hidden_for_playback = False
        self._editor_backup = None
        self._modal_restore_job = None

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
        try:
            # 子窗口（含 ttk 控件）的事件也会冒泡到 toplevel 绑定，处理时只认 root 自身
            self.root.bind("<Map>", self._on_root_map, add="+")
            self.root.bind("<FocusIn>", self._on_root_focus, add="+")
        except Exception:
            pass

        self._apply_window_geometry()
        self._apply_topmost()
        self._set_state("就绪")
        self._set_busy_state()

    # ---------- 窗口标题读秒（任务栏按钮可见） ----------
    def _set_window_title(self, text):
        text = str(text)
        if text == self._title_text:
            return
        self._title_text = text
        try:
            self.root.title(text)
        except Exception:
            pass

    def _stop_title_timer(self):
        job = self._title_job
        self._title_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass

    def _restore_window_title(self):
        self._stop_title_timer()
        self._title_phase = "idle"
        self._set_window_title(appmeta.window_title())

    def _start_title_timer(self, phase):
        self._stop_title_timer()
        self._title_phase = phase
        self._title_tick()

    def _title_tick(self):
        self._title_job = None
        phase = self._title_phase
        if phase == "idle" or self._closed:
            return
        try:
            if phase == "record":
                started = self._record_started_at
                elapsed = time.monotonic() - started if started is not None else 0.0
                self._set_window_title(
                    "%s · 录制 %s" % (appmeta.window_title(), display.format_clock(elapsed))
                )
            elif phase == "countdown":
                seconds = max(0, int(math.ceil(self._countdown_remaining_ms / 1000.0)))
                self._set_window_title(
                    "%s · 即将回放 %d 秒" % (appmeta.window_title(), seconds)
                )
            elif phase == "play":
                started = self._playback_started_at
                elapsed = time.monotonic() - started if started is not None else 0.0
                current_loop = max(1, int(self._current_loop))
                if self._playback_loops == 0:
                    loop_text = "第 %d 轮" % current_loop
                else:
                    loop_text = "%d/%d" % (current_loop, max(1, int(self._playback_loops)))
                self._set_window_title(
                    "%s · 回放 %s %s"
                    % (appmeta.window_title(), loop_text, display.format_clock(elapsed))
                )
        except Exception:
            pass
        if self._title_phase != "idle" and not self._closed:
            try:
                self._title_job = self.root.after(TITLE_TICK_MS, self._title_tick)
            except Exception:
                self._title_job = None

    # ---------- 回放窗口隐藏 / 恢复 ----------
    def _hide_main_for_playback(self):
        """编辑内回放时最小化主窗口到任务栏：保留任务栏按钮（显示轮数与读秒）且不遮挡点击目标。"""
        self._main_hidden_for_playback = True
        try:
            self.root.iconify()
        except Exception:
            pass

    def _restore_main_window(self):
        """恢复回放时最小化的主窗口；按标志位恢复而不是依赖 state() 判断，避免恢复被跳过。"""
        if not self._main_hidden_for_playback:
            return
        self._main_hidden_for_playback = False
        for action in (
            lambda: self.root.deiconify(),
            lambda: self.root.state("normal"),
            lambda: self.root.lift(),
        ):
            try:
                action()
            except Exception:
                pass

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

    # ---------- 模态子窗口恢复（返回桌面后重新显示） ----------
    @staticmethod
    def _window_exists(window):
        if window is None:
            return False
        try:
            return bool(window.winfo_exists())
        except Exception:
            return False

    def _restore_modal_window(self, window):
        """把已有的编辑/帮助窗口恢复到前台并重新抓取；失败逐项忽略。"""
        if not self._window_exists(window):
            return False
        for action in (
            lambda: window.deiconify(),
            lambda: window.state("normal"),
            lambda: window.lift(),
            lambda: window.focus_force(),
            lambda: window.grab_set(),
        ):
            try:
                action()
            except Exception:
                pass
        try:
            window.update_idletasks()
        except Exception:
            pass
        return True

    def _on_root_map(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        if self._closed:
            return
        self._schedule_modal_restore()

    def _on_root_focus(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        if self._closed:
            return
        self._schedule_modal_restore()

    def _schedule_modal_restore(self):
        if self._modal_restore_job is not None:
            return
        if not self._window_exists(self.editor) and not self._window_exists(self.help_window):
            return
        try:
            self._modal_restore_job = self.root.after(50, self._restore_modal_child_if_needed)
        except Exception:
            self._modal_restore_job = None

    def _restore_modal_child_if_needed(self):
        self._modal_restore_job = None
        if self._closed or self.playing or self.recording:
            return
        window = None
        if self._window_exists(self.editor):
            window = self.editor
        elif self._window_exists(self.help_window):
            window = self.help_window
        if window is None:
            return
        try:
            if window.state() == "normal" and window.winfo_viewable():
                try:
                    window.grab_set()
                except Exception:
                    pass
                return
        except Exception:
            pass
        self._restore_modal_window(window)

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
        self._record_started_at = time.monotonic()
        self._start_title_timer("record")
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
            self._record_started_at = None
            self._restore_window_title()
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
            self._hide_main_for_playback()

        countdown_ms = model.playback_countdown_ms(self.config)
        if countdown_ms <= 0:
            self._begin_playback()
            return True

        self._counting_down = True
        self._countdown_remaining_ms = countdown_ms
        self._start_title_timer("countdown")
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
        base_dir = os.path.dirname(self.flow_path) if self.flow_path else None
        self._playback_started_at = time.monotonic()
        self._start_title_timer("play")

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
                        base_dir=base_dir,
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
                # 只投递结果，不在这里停止 Esc 监视器或写日志：
                # worker 线程碰主线程状态会与 _on_play_done 形成竞态，导致窗口恢复被跳过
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
        self._playback_started_at = None
        self._restore_window_title()
        self._set_busy_state()
        self._set_state("就绪")
        self.set_status(status_text)
        self._append_log(log_message)
        if pending is None:
            return
        if pending["hide_main"]:
            self._restore_main_window()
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
            try:
                self._on_play_done(event[1], event[2], event[3])
            finally:
                # 兜底：_on_play_done 中途异常也不能让主窗口停留在最小化/隐藏状态
                if event[2]:
                    self._restore_main_window()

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
        self._playback_started_at = None
        # 先恢复标题与窗口，再做状态更新/错误弹窗/回调，避免中途异常导致窗口回不来
        try:
            self._restore_window_title()
        except Exception:
            pass
        if hide_main:
            self._restore_main_window()
        try:
            try:
                self._esc_watcher_stop()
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
            elif status == "stopped":
                self.set_status(
                    "回放已终止（%d 轮，耗时 %.1f 毫秒）"
                    % (executed_loops, float(getattr(result, "elapsed_ms", 0.0)))
                )
                self._set_state("已完成")
                step_no = self._last_step_index + 1
                self.progress_var.set(
                    "已终止于第 %d 步" % step_no if step_no > 0 else "已终止"
                )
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
        finally:
            if hide_main:
                self._restore_main_window()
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
        if self.help_window is not None and not self._window_exists(self.help_window):
            self.help_window = None
        if self.recording or self.playing or self.help_window is not None:
            return None
        if self.editor is not None:
            if self._window_exists(self.editor):
                self._restore_modal_window(self.editor)
                return self.editor
            # 窗口已被外部销毁：清掉失效引用后重新创建
            self.editor = None
            self._editor_backup = None
        if not self.sync_settings_from_ui(strict=True):
            return None
        # 打开编辑先备份当前动作流与路径，取消时原样恢复
        self._editor_backup = {
            "flow": copy.deepcopy(self.flow) if self.flow is not None else None,
            "flow_path": self.flow_path,
        }
        if self.flow is None:
            flow = model.new_flow("未命名", winapi.get_screen_size())
            settings = self._parsed_settings or dict(model.DEFAULT_SETTINGS)
            flow["settings"] = dict(settings)
            self.flow = flow
            self.flow_path = None
            self._update_file_info()

        def on_apply(working_flow):
            candidate = copy.deepcopy(working_flow)
            if self.flow_path:
                try:
                    model.save_flow(self.flow_path, candidate)
                except Exception as exc:
                    self.set_status("保存失败：%s" % exc)
                    try:
                        messagebox.showerror("保存失败", str(exc))
                    except Exception:
                        pass
                    return False
                self.flow = candidate
                self.set_status("编辑已应用并已保存：%s" % self.flow_path)
            else:
                self.flow = candidate
                self.set_status("编辑已应用（未导出）")
            self._editor_backup = None
            self._update_file_info()
            return True

        def on_cancel():
            backup = self._editor_backup
            self._editor_backup = None
            if backup is None:
                return
            self.flow = (
                copy.deepcopy(backup["flow"]) if backup.get("flow") is not None else None
            )
            self.flow_path = backup.get("flow_path")
            self._update_file_info()
            self.set_status("已取消编辑（已恢复编辑前状态）")

        def on_close():
            self.editor = None
            self._editor_backup = None
            self._set_busy_state()

        try:
            editor = EditorWindow(
                self, copy.deepcopy(self.flow), on_apply, on_close, on_cancel=on_cancel
            )
        except Exception as exc:
            self._editor_backup = None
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
        if self.editor is not None and not self._window_exists(self.editor):
            self.editor = None
        if self.recording or self.playing or self.editor is not None:
            return None
        if self.help_window is not None:
            if self._window_exists(self.help_window):
                self._restore_modal_window(self.help_window)
                return self.help_window
            self.help_window = None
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
        self._stop_title_timer()
        self._title_phase = "idle"
        self._main_hidden_for_playback = False
        self._editor_backup = None
        job = self._modal_restore_job
        self._modal_restore_job = None
        if job is not None:
            try:
                self.root.after_cancel(job)
            except Exception:
                pass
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
    def __init__(self, app, flow, on_apply, on_close=None, on_cancel=None):
        super().__init__(app.root)
        self.app = app
        self.flow = copy.deepcopy(flow)
        if not isinstance(self.flow.get("steps"), list):
            self.flow["steps"] = []
        self.steps = self.flow["steps"]
        self.on_apply = on_apply
        self.on_close = on_close
        self.on_cancel = on_cancel
        self.selected_index = -1
        self.selected_indices = []
        self._clipboard_steps = []
        self._drag_state = None
        self._drop_tagged = []
        self.batch_delay_var = None
        self.batch_delay_entry = None
        self.batch_delay_button = None
        self.select_same_button = None
        self._suppress_auto_commit = False
        self._suppress_condition_events = False
        self._conditions = []
        self._condition_index = -1
        self.conditions_tree = None
        self.add_condition_button = None
        self.repick_condition_button = None
        self.delete_condition_button = None
        self.condition_up_button = None
        self.condition_down_button = None
        self._target_flow_entry = None
        self._target_flow_button = None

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
        # 隐藏/最小化时释放 grab，恢复显示时重新 grab，避免返回桌面后隐藏窗口拦住主窗口
        try:
            self.bind("<Unmap>", self._on_window_unmap, add="+")
            self.bind("<Map>", self._on_window_map, add="+")
        except Exception:
            pass

        self._build_layout()
        self.refresh_list(select_index=-1)
        try:
            self.update_idletasks()
            self.grab_set()
        except Exception:
            pass

    def _on_window_unmap(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if self._closed:
            return
        try:
            self.grab_release()
        except Exception:
            pass

    def _on_window_map(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if self._closed:
            return
        try:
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
            selectmode="extended",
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
        self.tree.bind("<Control-c>", self._on_copy_key)
        self.tree.bind("<Control-v>", self._on_paste_key)
        self.tree.bind("<Control-d>", self._on_duplicate_key)
        self.tree.bind("<ButtonPress-1>", self._on_tree_press)
        self.tree.bind("<B1-Motion>", self._on_tree_drag)
        self.tree.bind("<ButtonRelease-1>", self._on_tree_release)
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
        self.select_same_button = ttk.Button(
            edit_row,
            text="选中相同动作",
            width=13,
            style="Quiet.TButton",
            command=lambda: self._safe(self.select_same_steps),
        )
        for button in (
            self.copy_button,
            self.delete_button,
            self.up_button,
            self.down_button,
            self.toggle_button,
            self.select_same_button,
        ):
            button.pack(side="left", padx=(0, 3))

        batch_row = ttk.Frame(left)
        batch_row.pack(fill="x", pady=2)
        ttk.Label(batch_row, text="批量等待（毫秒）").pack(side="left")
        self.batch_delay_var = tk.StringVar(master=self, value="")
        self.batch_delay_entry = ttk.Entry(
            batch_row, textvariable=self.batch_delay_var, width=8
        )
        self.batch_delay_entry.pack(side="left", padx=(4, 4))
        self.batch_delay_button = ttk.Button(
            batch_row,
            text="应用到选中",
            width=11,
            style="Quiet.TButton",
            command=lambda: self._safe(self.apply_batch_delay),
        )
        self.batch_delay_button.pack(side="left")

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
            text="应用修改",
            width=12,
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
        # 拖拽落点高亮最先配置，优先级最高，能压过斑马纹与长等待底色
        self.tree.tag_configure(
            "drop_target", background=colors["select_bg"], foreground=colors["select_text"]
        )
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

    def refresh_list(self, select_index=None, select_indices=None):
        self._suppress_auto_commit = True
        try:
            self._refresh_list_inner(select_index, select_indices)
        finally:
            self._suppress_auto_commit = False

    def _refresh_list_inner(self, select_index=None, select_indices=None):
        self._stop_test()
        if select_indices is not None:
            indices = []
            for value in select_indices:
                try:
                    index = int(value)
                except (TypeError, ValueError):
                    continue
                if 0 <= index < len(self.steps) and index not in indices:
                    indices.append(index)
            indices.sort()
            if isinstance(select_index, int) and select_index in indices:
                main_index = select_index
            else:
                main_index = indices[0] if indices else -1
        else:
            if select_index is None:
                select_index = self.selected_index
            if isinstance(select_index, int) and 0 <= select_index < len(self.steps):
                indices = [select_index]
                main_index = select_index
            else:
                indices = []
                main_index = -1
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
        if indices:
            self.selected_indices = list(indices)
            self.selected_index = main_index
            try:
                self.tree.selection_set([str(i) for i in indices])
                self.tree.focus(str(main_index))
                self.tree.see(str(main_index))
            except Exception:
                pass
            self._load_form(main_index)
        else:
            self.selected_index = -1
            self.selected_indices = []
            self._clear_form()
        self._update_buttons()

    def _restore_tree_selection(self):
        """把 Treeview 选区/focus 恢复到当前 selected_*，用于提交失败时阻止切换。"""
        self._suppress_auto_commit = True
        try:
            if self.selected_indices:
                valid = [
                    str(i)
                    for i in self.selected_indices
                    if isinstance(i, int) and 0 <= i < len(self.steps)
                ]
                if valid:
                    self.tree.selection_set(valid)
                    if 0 <= self.selected_index < len(self.steps):
                        self.tree.focus(str(self.selected_index))
            else:
                try:
                    self.tree.selection_remove(*self.tree.selection())
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            self._suppress_auto_commit = False

    def select_step(self, index):
        self._stop_test()
        if (
            isinstance(index, int)
            and 0 <= index < len(self.steps)
            and index != self.selected_index
        ):
            if not self._commit_before_change():
                return
        if not isinstance(index, int) or index < 0 or index >= len(self.steps):
            self._suppress_auto_commit = True
            try:
                self.selected_index = -1
                self.selected_indices = []
                try:
                    self.tree.selection_remove(*self.tree.selection())
                except Exception:
                    pass
            finally:
                self._suppress_auto_commit = False
            self._clear_form()
            self._update_buttons()
            return
        self.selected_index = index
        self.selected_indices = [index]
        self._suppress_auto_commit = True
        try:
            self.tree.selection_set(str(index))
            self.tree.focus(str(index))
            self.tree.see(str(index))
        except Exception:
            pass
        finally:
            self._suppress_auto_commit = False
        self._load_form(index)
        self._update_buttons()

    def _on_tree_select(self, event=None):
        if self._suppress_auto_commit:
            return
        try:
            selection = self.tree.selection()
        except Exception:
            return
        if not selection:
            return
        indices = []
        for iid in selection:
            try:
                index = int(iid)
            except (TypeError, ValueError):
                continue
            if 0 <= index < len(self.steps) and index not in indices:
                indices.append(index)
        if not indices:
            return
        indices.sort()
        main_index = None
        try:
            focus_iid = self.tree.focus()
            if focus_iid:
                focus_index = int(focus_iid)
                if focus_index in indices:
                    main_index = focus_index
        except (TypeError, ValueError):
            main_index = None
        if main_index is None:
            if self.selected_index in indices:
                main_index = self.selected_index
            else:
                main_index = indices[0]
        if indices == self.selected_indices and main_index == self.selected_index:
            return
        main_changed = main_index != self.selected_index
        if main_changed:
            # 点击其他动作 = 保存当前动作；表单非法时留在原动作
            if not self._commit_before_change():
                self._restore_tree_selection()
                return
        self.selected_indices = indices
        self.selected_index = main_index
        if main_changed:
            self._load_form(main_index)
        else:
            self._update_header()
        self._update_buttons()

    def _update_header(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            text = "请选择左侧步骤"
        else:
            step_type = self.steps[index].get("type", "")
            text = "第 %d 步：%s" % (index + 1, display.step_type_label(step_type))
            if len(self.selected_indices) > 1:
                text = "已选中 %d 项，当前编辑第 %d 步：%s" % (
                    len(self.selected_indices),
                    index + 1,
                    display.step_type_label(step_type),
                )
        try:
            self.header_var.set(text)
        except Exception:
            pass

    def _update_buttons(self):
        indices = [
            i for i in self.selected_indices if isinstance(i, int) and 0 <= i < len(self.steps)
        ]
        has_selection = 0 <= self.selected_index < len(self.steps)
        multi = len(indices) > 1
        single_state = "normal" if has_selection else "disabled"
        multi_state = "normal" if indices else "disabled"
        for button in (
            self.copy_button,
            self.delete_button,
            self.toggle_button,
            self.select_same_button,
        ):
            try:
                button.config(state=multi_state)
            except Exception:
                pass
        for button in (self.up_button, self.down_button, self.debug_play_button):
            try:
                button.config(state="disabled" if multi else single_state)
            except Exception:
                pass
        try:
            self.batch_delay_button.config(state=multi_state)
        except Exception:
            pass
        convert_state = "disabled"
        if has_selection and not multi:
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
        self._conditions = []
        self._condition_index = -1
        self.conditions_tree = None
        self.add_condition_button = None
        self.repick_condition_button = None
        self.delete_condition_button = None
        self.condition_up_button = None
        self.condition_down_button = None
        self._target_flow_entry = None
        self._target_flow_button = None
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
        previous = self._suppress_auto_commit
        self._suppress_auto_commit = True
        try:
            self._load_form_inner(index)
        finally:
            self._suppress_auto_commit = previous

    def _load_form_inner(self, index):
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
        self._conditions = []
        self._condition_index = -1
        self.conditions_tree = None
        self.add_condition_button = None
        self.repick_condition_button = None
        self.delete_condition_button = None
        self.condition_up_button = None
        self.condition_down_button = None
        self._target_flow_entry = None
        self._target_flow_button = None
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
        self._update_header()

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
            modifiers_var = add_var("modifiers", step.get("modifiers", ""))
            self._make_entry_row(
                row, "修饰键（如 ctrl+shift）", modifiers_var, width=20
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
            modifiers_var = add_var("modifiers", step.get("modifiers", ""))
            self._make_entry_row(
                row, "修饰键（如 ctrl+shift）", modifiers_var, width=20
            )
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

        elif step_type == "wait_conditions":
            params = model.multi_wait_params(step)
            raw_conditions = step.get("conditions")
            if isinstance(raw_conditions, list):
                for raw in raw_conditions:
                    if not isinstance(raw, dict):
                        continue
                    item = copy.deepcopy(raw)
                    cond_params = model.condition_params(item)
                    for key in ("mode", "tolerance", "min_match_ratio", "stable_hits"):
                        item[key] = cond_params[key]
                    self._conditions.append(item)
            self._condition_index = 0 if self._conditions else -1

            poll_var = add_var("poll_ms", display.format_number(params["poll_ms"]))
            self._make_entry_row(row, "轮询间隔（毫秒）", poll_var)
            row += 1
            timeout_var = add_var(
                "timeout_ms", display.format_number(params["timeout_ms"])
            )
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
            on_match_var = add_var(
                "on_match",
                _combo_display_label(
                    params["on_match"],
                    display.on_match_label,
                    display.on_match_from_label,
                    "continue",
                ),
            )
            on_match_combo = self._make_combo_row(
                row,
                "满足后",
                on_match_var,
                [display.on_match_label(v) for v in ("continue", "call_flow")],
            )
            on_match_combo.bind(
                "<<ComboboxSelected>>",
                lambda _event=None: self._update_target_flow_state(),
            )
            row += 1
            target_var = add_var("target_flow", params["target_flow"] or "")
            self._target_flow_entry = self._make_entry_row(
                row, "调用动作流", target_var, width=30
            )
            row += 1
            self._target_flow_button = ttk.Button(
                self.form_frame,
                text="选择动作流…",
                style="Quiet.TButton",
                command=lambda: self._safe(self._choose_target_flow),
            )
            self._target_flow_button.grid(
                row=row, column=0, columnspan=2, sticky="w", pady=2
            )
            row += 1

            ttk.Label(
                self.form_frame, text="条件列表（全部满足才放行）", anchor="w"
            ).grid(row=row, column=0, columnspan=2, sticky="w", pady=(4, 2))
            row += 1
            cond_frame = ttk.Frame(self.form_frame)
            cond_frame.grid(row=row, column=0, columnspan=2, sticky="we", pady=2)
            row += 1
            self.conditions_tree = ttk.Treeview(
                cond_frame,
                columns=("index", "mode", "region", "detail"),
                show="headings",
                selectmode="browse",
                height=4,
            )
            for column_id, title, width in (
                ("index", "序号", 44),
                ("mode", "模式", 76),
                ("region", "区域", 130),
                ("detail", "参数", 140),
            ):
                self.conditions_tree.heading(column_id, text=title)
                self.conditions_tree.column(
                    column_id,
                    width=width,
                    minwidth=width,
                    anchor="w",
                    stretch=(column_id == "detail"),
                )
            self.conditions_tree.pack(side="left", fill="both", expand=True)
            cond_scroll = ttk.Scrollbar(
                cond_frame, orient="vertical", command=self.conditions_tree.yview
            )
            self.conditions_tree.configure(yscrollcommand=cond_scroll.set)
            cond_scroll.pack(side="right", fill="y")
            self.conditions_tree.bind("<<TreeviewSelect>>", self._on_condition_select)

            cond_buttons = ttk.Frame(self.form_frame)
            cond_buttons.grid(row=row, column=0, columnspan=2, sticky="w", pady=2)
            row += 1
            self.add_condition_button = ttk.Button(
                cond_buttons,
                text="添加条件",
                style="Quiet.TButton",
                command=lambda: self._safe(self._add_condition),
            )
            self.repick_condition_button = ttk.Button(
                cond_buttons,
                text="重新拾取所选",
                style="Quiet.TButton",
                command=lambda: self._safe(self._repick_condition),
            )
            self.delete_condition_button = ttk.Button(
                cond_buttons,
                text="删除所选",
                style="Quiet.TButton",
                command=lambda: self._safe(self._delete_condition),
            )
            self.condition_up_button = ttk.Button(
                cond_buttons,
                text="上移",
                width=5,
                style="Quiet.TButton",
                command=lambda: self._safe(self._move_condition, -1),
            )
            self.condition_down_button = ttk.Button(
                cond_buttons,
                text="下移",
                width=5,
                style="Quiet.TButton",
                command=lambda: self._safe(self._move_condition, 1),
            )
            for button in (
                self.add_condition_button,
                self.repick_condition_button,
                self.delete_condition_button,
                self.condition_up_button,
                self.condition_down_button,
            ):
                button.pack(side="left", padx=(0, 3))

            selected_cond = (
                self._conditions[self._condition_index]
                if 0 <= self._condition_index < len(self._conditions)
                else None
            )
            cond_region = (
                selected_cond.get("region")
                if isinstance(selected_cond, dict)
                and isinstance(selected_cond.get("region"), dict)
                else {}
            )
            cond_params = (
                model.condition_params(selected_cond)
                if isinstance(selected_cond, dict)
                else dict(model.WAIT_DEFAULTS)
            )
            for key, label, default in (
                ("cond_x", "条件区域 X", cond_region.get("x", 0)),
                ("cond_y", "条件区域 Y", cond_region.get("y", 0)),
                ("cond_w", "条件区域宽度", cond_region.get("w", 40)),
                ("cond_h", "条件区域高度", cond_region.get("h", 40)),
            ):
                var = add_var(key, display.format_number(default))
                self._make_entry_row(row, label, var)
                row += 1
            mode_var = add_var(
                "cond_mode",
                _combo_display_label(
                    cond_params["mode"],
                    display.mode_label,
                    display.mode_from_label,
                    "match",
                ),
            )
            self._make_combo_row(
                row,
                "条件模式",
                mode_var,
                [display.mode_label(m) for m in ("match", "not_match")],
            )
            row += 1
            tolerance_var = add_var(
                "cond_tolerance", display.format_number(cond_params["tolerance"])
            )
            self._make_entry_row(row, "条件颜色容差（0～255）", tolerance_var)
            row += 1
            ratio_var = add_var(
                "cond_min_match_ratio",
                display.format_number(cond_params["min_match_ratio"]),
            )
            self._make_entry_row(row, "条件最低匹配比例（0～1）", ratio_var)
            row += 1
            stable_var = add_var(
                "cond_stable_hits", display.format_number(cond_params["stable_hits"])
            )
            self._make_entry_row(row, "条件连续命中次数", stable_var)
            row += 1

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
            row += 1
            self.test_button = ttk.Button(
                button_frame,
                text="测试",
                style="Quiet.TButton",
                command=lambda: self._safe(self.start_or_stop_test),
            )
            self.test_button.pack(side="left")
            ttk.Label(
                self.form_frame,
                textvariable=self.test_result_var,
                anchor="w",
                justify="left",
                wraplength=320,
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
            self._refresh_conditions_tree(select_index=self._condition_index)
            self._load_condition_fields()
            self._update_target_flow_state()
            self._update_condition_buttons()

        elif step_type == "stop_playback":
            pass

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
        if self._form_step_type == "wait_conditions":
            baseline = None
            if 0 <= self._condition_index < len(self._conditions):
                baseline = self._conditions[self._condition_index].get("baseline")
            if baseline is not None:
                self._baseline_label_var.set(
                    "所选条件基准颜色：已采集（5×5，重新拾取可更新）"
                )
            else:
                self._baseline_label_var.set(
                    "所选条件基准颜色：未采集（请点“重新拾取所选”）"
                )
            return
        if self._form_baseline is not None:
            self._baseline_label_var.set("基准颜色：已采集（5×5，重新拾取可更新）")
        else:
            self._baseline_label_var.set("基准颜色：未采集（请点“拾取区域”）")

    # ---------- 多条件等待：条件列表与子表单 ----------
    @staticmethod
    def _condition_row_values(index, condition):
        region = (
            condition.get("region")
            if isinstance(condition.get("region"), dict)
            else {}
        )
        params = model.condition_params(condition)
        return (
            "%d" % (index + 1),
            display.mode_label(params["mode"]),
            "(%s, %s, %s×%s)"
            % (
                display.format_number(region.get("x", 0)),
                display.format_number(region.get("y", 0)),
                display.format_number(region.get("w", 0)),
                display.format_number(region.get("h", 0)),
            ),
            "容差 %s 比例 %s 连续 %s"
            % (
                display.format_number(params["tolerance"]),
                display.format_number(params["min_match_ratio"]),
                display.format_number(params["stable_hits"]),
            ),
        )

    def _refresh_conditions_tree(self, select_index=None):
        tree = self.conditions_tree
        if tree is None:
            return
        if select_index is None:
            select_index = self._condition_index
        self._suppress_condition_events = True
        try:
            children = tree.get_children()
            if children:
                tree.delete(*children)
            for index, condition in enumerate(self._conditions):
                try:
                    tree.insert(
                        "",
                        "end",
                        iid=str(index),
                        values=self._condition_row_values(index, condition),
                    )
                except Exception:
                    pass
            if (
                isinstance(select_index, int)
                and 0 <= select_index < len(self._conditions)
            ):
                tree.selection_set(str(select_index))
                tree.focus(str(select_index))
                tree.see(str(select_index))
        except Exception:
            pass
        finally:
            self._suppress_condition_events = False
        self._update_condition_buttons()

    def _update_condition_buttons(self):
        has_condition = 0 <= self._condition_index < len(self._conditions)
        count = len(self._conditions)
        for button in (
            self.repick_condition_button,
            self.delete_condition_button,
        ):
            if button is not None:
                try:
                    button.config(state="normal" if has_condition else "disabled")
                except Exception:
                    pass
        if self.condition_up_button is not None:
            try:
                self.condition_up_button.config(
                    state="normal" if has_condition and self._condition_index > 0 else "disabled"
                )
            except Exception:
                pass
        if self.condition_down_button is not None:
            try:
                self.condition_down_button.config(
                    state=(
                        "normal"
                        if has_condition and self._condition_index < count - 1
                        else "disabled"
                    )
                )
            except Exception:
                pass

    def _load_condition_fields(self):
        if not any(key in self.field_vars for key in ("cond_x", "cond_mode")):
            return
        condition = (
            self._conditions[self._condition_index]
            if 0 <= self._condition_index < len(self._conditions)
            else None
        )
        region = (
            condition.get("region")
            if isinstance(condition, dict) and isinstance(condition.get("region"), dict)
            else {}
        )
        params = (
            model.condition_params(condition)
            if isinstance(condition, dict)
            else dict(model.WAIT_DEFAULTS)
        )
        values = {
            "cond_x": display.format_number(region.get("x", 0)),
            "cond_y": display.format_number(region.get("y", 0)),
            "cond_w": display.format_number(region.get("w", 40)),
            "cond_h": display.format_number(region.get("h", 40)),
            "cond_mode": display.mode_label(params["mode"]),
            "cond_tolerance": display.format_number(params["tolerance"]),
            "cond_min_match_ratio": display.format_number(params["min_match_ratio"]),
            "cond_stable_hits": display.format_number(params["stable_hits"]),
        }
        for key, value in values.items():
            var = self.field_vars.get(key)
            if var is not None:
                try:
                    var.set(value)
                except Exception:
                    pass
        self._update_baseline_label()
        self._update_condition_buttons()

    def _parse_condition_fields(self):
        region = {
            "x": self._read_int("cond_x", "条件区域 X"),
            "y": self._read_int("cond_y", "条件区域 Y"),
            "w": self._read_int("cond_w", "条件区域宽度"),
            "h": self._read_int("cond_h", "条件区域高度"),
        }
        mode = _parse_choice_label(
            self._get_str("cond_mode", "匹配基准"),
            "匹配基准",
            display.mode_from_label,
            "条件模式",
        )
        baseline = None
        if 0 <= self._condition_index < len(self._conditions):
            baseline = self._conditions[self._condition_index].get("baseline")
        return {
            "region": region,
            "baseline": copy.deepcopy(baseline),
            "mode": mode,
            "tolerance": self._read_int("cond_tolerance", "条件颜色容差"),
            "min_match_ratio": self._read_number(
                "cond_min_match_ratio", "条件最低匹配比例"
            ),
            "stable_hits": self._read_int("cond_stable_hits", "条件连续命中次数"),
        }

    def _validate_condition(self, condition):
        probe = {
            "type": "wait_conditions",
            "conditions": [condition],
            "poll_ms": model.WAIT_DEFAULTS["poll_ms"],
            "timeout_ms": model.WAIT_DEFAULTS["timeout_ms"],
            "on_timeout": "fail",
            "on_match": "continue",
            "target_flow": "",
        }
        return model.validate_step(probe)

    def _commit_condition_fields(self, show_error=True):
        index = self._condition_index
        if not (isinstance(index, int) and 0 <= index < len(self._conditions)):
            return True
        if not any(key in self.field_vars for key in ("cond_x", "cond_mode")):
            return True
        try:
            condition = self._parse_condition_fields()
            errors = self._validate_condition(condition)
            if errors:
                raise ValueError("\n".join(errors))
        except ValueError as exc:
            if show_error:
                try:
                    messagebox.showerror("字段错误", str(exc))
                except Exception:
                    pass
            return False
        self._conditions[index] = condition
        if self.conditions_tree is not None:
            try:
                self.conditions_tree.item(
                    str(index),
                    values=self._condition_row_values(index, condition),
                )
            except Exception:
                pass
        self._update_baseline_label()
        return True

    def _on_condition_select(self, event=None):
        if self._suppress_condition_events or self.conditions_tree is None:
            return
        try:
            selection = self.conditions_tree.selection()
        except Exception:
            return
        if not selection:
            return
        try:
            new_index = int(selection[0])
        except (TypeError, ValueError):
            return
        if not (0 <= new_index < len(self._conditions)):
            return
        if new_index == self._condition_index:
            return
        if 0 <= self._condition_index < len(self._conditions):
            if not self._commit_condition_fields(show_error=True):
                # 恢复原选中，避免未保存的条件修改丢失
                self._suppress_condition_events = True
                try:
                    self.conditions_tree.selection_set(str(self._condition_index))
                    self.conditions_tree.focus(str(self._condition_index))
                except Exception:
                    pass
                finally:
                    self._suppress_condition_events = False
                return
        self._condition_index = new_index
        self._load_condition_fields()
        self._update_condition_buttons()

    def _add_condition(self):
        if not self._commit_condition_fields(show_error=True):
            return
        picked = self._pick_region_with_hide()
        if picked is None:
            return
        region, baseline = picked
        condition = model.make_wait_condition(region, baseline, "match")
        self._conditions.append(condition)
        self._condition_index = len(self._conditions) - 1
        self._refresh_conditions_tree(select_index=self._condition_index)
        self._load_condition_fields()
        self._ensure_window_fits()

    def _repick_condition(self):
        index = self._condition_index
        if not (isinstance(index, int) and 0 <= index < len(self._conditions)):
            return
        if not self._commit_condition_fields(show_error=True):
            return
        picked = self._pick_region_with_hide()
        if picked is None:
            return
        region, baseline = picked
        self._conditions[index]["region"] = copy.deepcopy(region)
        self._conditions[index]["baseline"] = copy.deepcopy(baseline)
        self._refresh_conditions_tree(select_index=index)
        self._load_condition_fields()
        self._update_baseline_label()

    def _delete_condition(self):
        index = self._condition_index
        if not (isinstance(index, int) and 0 <= index < len(self._conditions)):
            return
        del self._conditions[index]
        if self._conditions:
            self._condition_index = min(index, len(self._conditions) - 1)
        else:
            self._condition_index = -1
        self._refresh_conditions_tree(select_index=self._condition_index)
        self._load_condition_fields()
        self._update_condition_buttons()

    def _move_condition(self, delta):
        index = self._condition_index
        if not (isinstance(index, int) and 0 <= index < len(self._conditions)):
            return
        if not self._commit_condition_fields(show_error=True):
            return
        new_index = index + int(delta)
        if new_index < 0 or new_index >= len(self._conditions):
            return
        self._conditions[index], self._conditions[new_index] = (
            self._conditions[new_index],
            self._conditions[index],
        )
        self._condition_index = new_index
        self._refresh_conditions_tree(select_index=new_index)
        self._load_condition_fields()

    def _update_target_flow_state(self):
        if self._target_flow_entry is None:
            return
        on_match = display.on_match_from_label(self._get_str("on_match", "继续本工作流"))
        state = "normal" if on_match == "call_flow" else "disabled"
        for widget in (self._target_flow_entry, self._target_flow_button):
            if widget is not None:
                try:
                    widget.config(state=state)
                except Exception:
                    pass

    def _choose_target_flow(self):
        try:
            initial_dir = self.app._last_file_dir()
        except Exception:
            initial_dir = None
        path = filedialog.askopenfilename(
            title="选择要调用的动作流",
            filetypes=[
                ("动作流文件", "*.macro.json"),
                ("JSON 文件", "*.json"),
                ("所有文件", "*.*"),
            ],
            initialdir=initial_dir,
        )
        if not path:
            return
        var = self.field_vars.get("target_flow")
        if var is not None:
            try:
                var.set(path)
            except Exception:
                pass
        on_match_var = self.field_vars.get("on_match")
        if on_match_var is not None:
            try:
                on_match_var.set(display.on_match_label("call_flow"))
            except Exception:
                pass
        self._update_target_flow_state()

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
    def _build_form_candidate(self):
        """从右侧表单构建候选步骤；字段解析失败抛 ValueError，未知类型返回 None。"""
        index = self.selected_index
        step_type = self._form_step_type or self.steps[index].get("type")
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
            modifiers_raw = self._get_str("modifiers").strip()
            if modifiers_raw:
                try:
                    modifier_vks = winapi.parse_modifiers(modifiers_raw)
                except ValueError as exc:
                    raise ValueError("修饰键不合法：%s" % exc)
                if modifier_vks:
                    candidate["modifiers"] = winapi.format_modifiers(modifier_vks)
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
            modifiers_raw = self._get_str("modifiers").strip()
            if modifiers_raw:
                try:
                    modifier_vks = winapi.parse_modifiers(modifiers_raw)
                except ValueError as exc:
                    raise ValueError("修饰键不合法：%s" % exc)
                if modifier_vks:
                    candidate["modifiers"] = winapi.format_modifiers(modifier_vks)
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
        elif step_type == "wait_conditions":
            if (
                0 <= self._condition_index < len(self._conditions)
                and any(key in self.field_vars for key in ("cond_x", "cond_mode"))
            ):
                condition = self._parse_condition_fields()
                errors = self._validate_condition(condition)
                if errors:
                    raise ValueError("\n".join(errors))
                self._conditions[self._condition_index] = condition
                if self.conditions_tree is not None:
                    try:
                        self.conditions_tree.item(
                            str(self._condition_index),
                            values=self._condition_row_values(
                                self._condition_index, condition
                            ),
                        )
                    except Exception:
                        pass
            candidate["conditions"] = copy.deepcopy(self._conditions)
            candidate["poll_ms"] = self._read_int("poll_ms", "轮询间隔")
            candidate["timeout_ms"] = self._read_number("timeout_ms", "超时时间")
            candidate["on_timeout"] = _parse_choice_label(
                self._get_str("on_timeout", "超时后停止"),
                "超时后停止",
                display.on_timeout_from_label,
                "超时处理",
            )
            candidate["on_match"] = _parse_choice_label(
                self._get_str("on_match", "继续本工作流"),
                "继续本工作流",
                display.on_match_from_label,
                "满足后处理",
            )
            candidate["target_flow"] = self._get_str("target_flow").strip()
        elif step_type == "stop_playback":
            pass
        else:
            return None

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
        return candidate

    def _commit_current_form(self, show_error=True):
        """校验并写回当前选中步骤（不重建列表，只原地更新该行）。"""
        index = self.selected_index
        if not (isinstance(index, int) and 0 <= index < len(self.steps)):
            return True
        if self._form_step_type is None:
            return True
        step_type = self.steps[index].get("type")
        if self._form_step_type != step_type:
            return True
        try:
            candidate = self._build_form_candidate()
            if candidate is None:
                return False
            errors = model.validate_step(candidate, index)
            if errors:
                raise ValueError("\n".join(errors))
        except ValueError as exc:
            if show_error:
                try:
                    messagebox.showerror("字段错误", str(exc))
                except Exception:
                    pass
            return False
        self.steps[index] = candidate
        try:
            self.tree.item(
                str(index),
                values=self._row_values(index, candidate),
                tags=self._row_tags(index, candidate),
            )
        except Exception:
            pass
        return True

    def _commit_before_change(self):
        """切换步骤或执行会改动列表的操作前，先保存当前表单。"""
        if self._suppress_auto_commit:
            return True
        if not (
            isinstance(self.selected_index, int)
            and 0 <= self.selected_index < len(self.steps)
        ):
            return True
        if self._form_step_type is None:
            return True
        return self._commit_current_form(show_error=True)

    def apply_form(self):
        index = self.selected_index
        if not (isinstance(index, int) and 0 <= index < len(self.steps)):
            return False
        if not self._commit_current_form(show_error=True):
            return False
        self.refresh_list(select_index=index)
        return True

    def _selected_step_indices(self):
        indices = []
        for value in self.selected_indices:
            if isinstance(value, int) and 0 <= value < len(self.steps) and value not in indices:
                indices.append(value)
        if not indices and 0 <= self.selected_index < len(self.steps):
            indices = [self.selected_index]
        return sorted(indices)

    def _insert_after_selection(self):
        indices = self._selected_step_indices()
        if indices:
            return max(indices) + 1
        return len(self.steps)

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
        if not self._commit_before_change():
            return
        if step_type == "wait_region":
            insert_at = self._insert_after_selection()
            picked = self._pick_region_with_hide()
            if picked is None:
                return
            region, baseline = picked
            try:
                step = model.make_wait_region_step(region, baseline, "match", "")
            except Exception:
                return
            # 新增动作默认带 50ms 执行前等待
            step["delay_ms"] = NEW_STEP_DELAY_MS
            self.steps.insert(insert_at, step)
            self.refresh_list(insert_at)
            return
        if step_type == "wait_conditions":
            insert_at = self._insert_after_selection()
            picked = self._pick_region_with_hide()
            if picked is None:
                return
            region, baseline = picked
            try:
                condition = model.make_wait_condition(region, baseline, "match")
                step = model.make_wait_conditions_step(
                    [condition], "continue", ""
                )
            except Exception:
                return
            step["delay_ms"] = NEW_STEP_DELAY_MS
            self.steps.insert(insert_at, step)
            self.refresh_list(insert_at)
            return
        try:
            step = model.default_step(step_type)
        except ValueError:
            return
        step["delay_ms"] = NEW_STEP_DELAY_MS
        insert_at = self._insert_after_selection()
        self.steps.insert(insert_at, step)
        self.refresh_list(insert_at)

    def delete_selected(self):
        indices = self._selected_step_indices()
        if not indices:
            return
        if not self._commit_before_change():
            return
        indices = self._selected_step_indices()
        if not indices:
            return
        self._stop_test()
        for index in reversed(indices):
            del self.steps[index]
        new_index = min(indices[0], len(self.steps) - 1)
        if new_index < 0:
            self.refresh_list(-1)
        else:
            self.refresh_list(new_index)

    def duplicate_selected(self):
        indices = self._selected_step_indices()
        if not indices:
            return
        if not self._commit_before_change():
            return
        indices = self._selected_step_indices()
        if not indices:
            return
        self._stop_test()
        copies = [copy.deepcopy(self.steps[i]) for i in indices]
        insert_at = indices[-1] + 1
        self.steps[insert_at:insert_at] = copies
        new_indices = list(range(insert_at, insert_at + len(copies)))
        if len(new_indices) == 1:
            self.refresh_list(new_indices[0])
        else:
            self.refresh_list(new_indices[0], select_indices=new_indices)

    def move_selected(self, delta):
        if len(self.selected_indices) > 1:
            return
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        if not self._commit_before_change():
            return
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
        indices = self._selected_step_indices()
        if not indices:
            return
        if not self._commit_before_change():
            return
        indices = self._selected_step_indices()
        if not indices:
            return
        for index in indices:
            step = self.steps[index]
            if model.is_enabled(step):
                step["enabled"] = False
            else:
                step.pop("enabled", None)
        main_index = self.selected_index if self.selected_index in indices else indices[0]
        if len(indices) == 1:
            self.refresh_list(main_index)
        else:
            self.refresh_list(main_index, select_indices=indices)

    # ---------- 复制/粘贴快捷键 ----------
    def copy_selected_to_clipboard(self):
        indices = self._selected_step_indices()
        if not indices:
            return False
        if not self._commit_before_change():
            return False
        indices = self._selected_step_indices()
        if not indices:
            return False
        self._clipboard_steps = [copy.deepcopy(self.steps[i]) for i in indices]
        self.app.set_status("已复制 %d 个动作" % len(self._clipboard_steps))
        return True

    def paste_clipboard(self):
        if not self._clipboard_steps:
            return False
        if not self._commit_before_change():
            return False
        self._stop_test()
        insert_at = self._insert_after_selection()
        copies = [copy.deepcopy(step) for step in self._clipboard_steps]
        self.steps[insert_at:insert_at] = copies
        new_indices = list(range(insert_at, insert_at + len(copies)))
        if len(new_indices) == 1:
            self.refresh_list(new_indices[0])
        else:
            self.refresh_list(new_indices[0], select_indices=new_indices)
        self.app.set_status("已粘贴 %d 个动作" % len(copies))
        return True

    def _on_copy_key(self, event=None):
        self.copy_selected_to_clipboard()
        return "break"

    def _on_paste_key(self, event=None):
        self.paste_clipboard()
        return "break"

    def _on_duplicate_key(self, event=None):
        self.duplicate_selected()
        return "break"

    # ---------- 批量等待时间 ----------
    def apply_batch_delay(self):
        indices = self._selected_step_indices()
        if not indices:
            return False
        if not self._commit_before_change():
            return False
        indices = self._selected_step_indices()
        if not indices:
            return False
        try:
            raw = self.batch_delay_var.get().strip() if self.batch_delay_var is not None else ""
        except Exception:
            raw = ""
        if not raw or not _NUMBER_RE.match(raw):
            try:
                messagebox.showerror("字段错误", "批量等待 必须是数字")
            except Exception:
                pass
            return False
        value = float(raw) if "." in raw else int(raw)
        if value < 0:
            try:
                messagebox.showerror("字段错误", "批量等待 必须是不小于 0 的数字")
            except Exception:
                pass
            return False
        for index in indices:
            step = self.steps[index]
            if value:
                step["delay_ms"] = value
            else:
                step.pop("delay_ms", None)
        main_index = self.selected_index if self.selected_index in indices else indices[0]
        if len(indices) == 1:
            self.refresh_list(main_index)
        else:
            self.refresh_list(main_index, select_indices=indices)
        self.app.set_status(
            "已为 %d 个动作设置等待时间 %s 毫秒"
            % (len(indices), display.format_number(value))
        )
        return True

    # ---------- 选中相同动作 ----------
    def select_same_steps(self):
        if not self._commit_before_change():
            return 0
        base_index = self.selected_index
        if not (0 <= base_index < len(self.steps)):
            indices = self._selected_step_indices()
            if not indices:
                return 0
            base_index = indices[0]
        signature = _action_signature(self.steps[base_index])
        matches = [
            index
            for index, step in enumerate(self.steps)
            if _action_signature(step) == signature
        ]
        if not matches:
            return 0
        main_index = base_index if base_index in matches else matches[0]
        self.selected_indices = list(matches)
        self.selected_index = main_index
        try:
            self.tree.selection_set([str(i) for i in matches])
            self.tree.focus(str(main_index))
            self.tree.see(str(main_index))
        except Exception:
            pass
        self._update_header()
        self._update_buttons()
        self.app.set_status("已选中 %d 个相同动作（忽略等待时间）" % len(matches))
        return len(matches)

    # ---------- 拖拽调整顺序 ----------
    def _clear_drop_target(self):
        for iid in getattr(self, "_drop_tagged", []):
            try:
                tags = list(self.tree.item(iid, "tags"))
                if "drop_target" in tags:
                    tags.remove("drop_target")
                    self.tree.item(iid, tags=tags)
            except Exception:
                pass
        self._drop_tagged = []

    def _show_drop_target(self, insert_at):
        self._clear_drop_target()
        try:
            children = self.tree.get_children()
        except Exception:
            return
        if 0 <= insert_at < len(children):
            iid = children[insert_at]
            try:
                tags = list(self.tree.item(iid, "tags"))
                if "drop_target" not in tags:
                    tags.append("drop_target")
                    self.tree.item(iid, tags=tags)
                self._drop_tagged = [iid]
            except Exception:
                pass

    def _drop_target_at(self, y):
        try:
            children = self.tree.get_children()
        except Exception:
            children = ()
        for position, iid in enumerate(children):
            try:
                bbox = self.tree.bbox(iid)
            except Exception:
                bbox = None
            if not bbox:
                continue
            top = int(bbox[1])
            height = int(bbox[3])
            if y < top + height / 2.0:
                return position
        return len(children)

    def _on_tree_press(self, event):
        self._drag_state = None
        try:
            iid = self.tree.identify_row(event.y)
        except Exception:
            iid = ""
        if not iid:
            return
        try:
            index = int(iid)
        except (TypeError, ValueError):
            return
        try:
            already_selected = iid in self.tree.selection()
        except Exception:
            already_selected = False
        if already_selected:
            moving = []
            for selected_iid in self.tree.selection():
                try:
                    selected_index = int(selected_iid)
                except (TypeError, ValueError):
                    continue
                if 0 <= selected_index < len(self.steps):
                    moving.append(selected_index)
            moving = sorted(set(moving)) or [index]
        else:
            moving = [index]
        self._drag_state = {
            "index": index,
            "x": int(event.x),
            "y": int(event.y),
            "dragging": False,
            "moving": moving,
            "insert_at": index,
        }

    def _on_tree_drag(self, event):
        state = self._drag_state
        if not state:
            return
        if not state["dragging"]:
            if (
                abs(int(event.y) - state["y"]) < TREE_DRAG_THRESHOLD
                and abs(int(event.x) - state["x"]) < TREE_DRAG_THRESHOLD
            ):
                return
            state["dragging"] = True
            try:
                self.tree.config(cursor="fleur")
            except Exception:
                pass
        target = self._drop_target_at(int(event.y))
        state["insert_at"] = target
        self._show_drop_target(target)
        return "break"

    def _on_tree_release(self, event=None):
        state = self._drag_state
        self._drag_state = None
        if not state:
            return
        self._clear_drop_target()
        if not state["dragging"]:
            return
        try:
            self.tree.config(cursor="")
        except Exception:
            pass
        moving = [
            index for index in state["moving"] if 0 <= index < len(self.steps)
        ]
        if not moving:
            return "break"
        if not self._commit_before_change():
            self._restore_tree_selection()
            return "break"
        insert_at = state["insert_at"]
        new_steps = _reorder_steps(self.steps, moving, insert_at)
        if new_steps == self.steps:
            return "break"
        self._stop_test()
        self.steps[:] = new_steps
        removed_before = sum(1 for index in moving if index < insert_at)
        new_target = max(0, min(insert_at - removed_before, len(self.steps) - len(moving)))
        new_indices = list(range(new_target, new_target + len(moving)))
        if len(new_indices) == 1:
            self.refresh_list(new_indices[0])
        else:
            self.refresh_list(new_indices[0], select_indices=new_indices)
        return "break"

    def convert_long_delay_to_wait(self):
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        if not self._commit_before_change():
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
        step_type = self.steps[index].get("type")
        if step_type not in ("wait_region", "wait_conditions"):
            return
        if not self.apply_form():
            return
        if self.test_button is None or self.test_canvas is None:
            return
        index = self.selected_index
        if not (0 <= index < len(self.steps)):
            return
        step = self.steps[index]
        if step.get("type") != step_type:
            return
        if step_type == "wait_region":
            if not isinstance(step.get("region"), dict) or step.get("baseline") is None:
                return
            params = model.wait_params(step)
        else:
            conditions = step.get("conditions")
            if not isinstance(conditions, list) or not conditions:
                return
            params = model.multi_wait_params(step)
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
            step_type = step.get("type")
            if step_type == "wait_region":
                if not isinstance(step.get("region"), dict):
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
            elif step_type == "wait_conditions":
                conditions = step.get("conditions")
                if not isinstance(conditions, list) or not conditions:
                    self._stop_test()
                    return
                selected = self._condition_index
                if not (0 <= selected < len(conditions)):
                    selected = 0
                parts = []
                selected_hits = None
                for cond_index, condition in enumerate(conditions):
                    if not isinstance(condition, dict) or not isinstance(
                        condition.get("region"), dict
                    ):
                        continue
                    cond_params = model.condition_params(condition)
                    evaluation = vision.evaluate_region(
                        condition["region"],
                        condition.get("baseline"),
                        cond_params["tolerance"],
                        cond_params["min_match_ratio"],
                    )
                    parts.append(
                        "条件 %d：匹配 %d/25 = %.1f%%（%s）"
                        % (
                            cond_index + 1,
                            evaluation.hit_count,
                            evaluation.ratio * 100.0,
                            "匹配基准"
                            if evaluation.matches_baseline
                            else "不匹配基准",
                        )
                    )
                    if cond_index == selected:
                        selected_hits = evaluation.hits
                if parts:
                    self.test_result_var.set("；".join(parts))
                if selected_hits is not None:
                    self._draw_test_cells(selected_hits)
            else:
                self._stop_test()
                return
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
        for action in (
            lambda: self.deiconify(),
            lambda: self.state("normal"),
            lambda: self.lift(),
            lambda: self.grab_set(),
        ):
            try:
                action()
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
                applied = self.on_apply(copy.deepcopy(self.flow))
            except Exception:
                applied = False
            if applied is False:
                return
        self._close_window(applied=True)

    def cancel(self):
        self._close_window(applied=False)

    def _close_window(self, applied=False):
        if self._closed:
            return
        self._closed = True
        self._stop_test()
        if not applied and self.on_cancel is not None:
            try:
                self.on_cancel()
            except Exception:
                pass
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
        # 隐藏时释放 grab，恢复显示时重新 grab，避免返回桌面后隐藏窗口拦住主窗口
        try:
            self.bind("<Unmap>", self._on_window_unmap, add="+")
            self.bind("<Map>", self._on_window_map, add="+")
        except Exception:
            pass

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

    def _on_window_unmap(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if self._closed:
            return
        try:
            self.grab_release()
        except Exception:
            pass

    def _on_window_map(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if self._closed:
            return
        try:
            self.grab_set()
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
