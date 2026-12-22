# -*- coding: utf-8 -*-
"""录制：全局低级钩子采集输入事件，StepBuilder 把事件归并成步骤。

StepBuilder 是纯逻辑，可脱离 Win32 单测（时间全部来自事件字典的 time 字段）；
Recorder 负责钩子线程、消息泵与事件队列，钩子回调只做注入过滤与入队。
"""
import copy
import ctypes
import queue
import sys
import threading
import time
from typing import Any, Callable, Dict, FrozenSet, List, Optional, Tuple

import model
import winapi

DRAG_THRESHOLD = 5
DOUBLE_CLICK_DISTANCE = 4
MOUSE_MOVE_STEP_DISTANCE = 10


class RecorderError(RuntimeError):
    """录制启动、钩子安装或采样失败时抛出。"""


def hotkey_signature_from_combo(combo: str) -> Tuple[FrozenSet[str], int]:
    """把热键文本转成 (修饰键 family 集合, 主键 vk)，解析失败抛 ValueError。"""
    modifiers, vk = winapi.parse_key_combo(combo)
    families = set()
    for modifier_vk in modifiers:
        family = winapi.MODIFIER_FAMILY.get(int(modifier_vk))
        if family:
            families.add(family)
    return frozenset(families), int(vk)


def hotkey_signatures_from_config(config: Dict[str, Any]) -> List[Tuple[FrozenSet[str], int]]:
    """读取配置中的三个热键签名；无法解析的项直接跳过，不影响其余热键。"""
    hotkeys = model.hotkeys_from_config(config)
    signatures = []
    for name in ("record", "play", "wait_at_cursor"):
        combo = hotkeys.get(name)
        if not combo:
            continue
        try:
            signature = hotkey_signature_from_combo(combo)
        except ValueError:
            continue
        if signature not in signatures:
            signatures.append(signature)
    return signatures


class StepBuilder:
    """把原始输入事件归并成动作步骤。"""

    def __init__(
        self,
        mouse_path: bool = False,
        hotkey_signatures: Optional[List[Tuple[FrozenSet[str], int]]] = None,
        condition_size: Tuple[int, int] = (40, 40),
        screen_size: Optional[Tuple[int, int]] = None,
        baseline_sampler: Optional[Callable[[Dict[str, int]], List[List[str]]]] = None,
    ):
        self.mouse_path = bool(mouse_path)
        self.hotkey_signatures = list(hotkey_signatures or ())
        self.condition_size = (int(condition_size[0]), int(condition_size[1]))
        if screen_size is None:
            screen_size = winapi.get_screen_size()
        self.screen_size = (int(screen_size[0]), int(screen_size[1]))
        self._baseline_sampler = baseline_sampler

        self.steps: List[Dict[str, Any]] = []
        # 时间基准：上一步的结束时刻（秒，monotonic）；None 表示下一步 delay 为 0
        self.last_step_time: Optional[float] = None
        self._last_click: Optional[Dict[str, Any]] = None
        self._wheel_remainder = 0
        self._pressed_vks = set()
        self._modifier_vks: List[int] = []
        self._suppress_mode = False
        self._pending_press: Optional[Dict[str, Any]] = None
        self._last_move_point: Optional[Tuple[int, int]] = None

    # ---------- 公共接口 ----------
    def handle_event(self, event: Dict[str, Any]) -> None:
        if not isinstance(event, dict):
            return
        kind = event.get("kind")
        if kind == "key_down":
            self._handle_key_down(event)
        elif kind == "key_up":
            self._handle_key_up(event)
        elif kind == "mouse_down":
            self._handle_mouse_down(event)
        elif kind == "mouse_up":
            self._handle_mouse_up(event)
        elif kind == "mouse_move":
            self._handle_mouse_move(event)
        elif kind == "wheel":
            self._handle_wheel(event)

    def insert_wait_here(self) -> Dict[str, Any]:
        cx, cy = winapi.get_cursor_pos()
        cx, cy = int(cx), int(cy)
        screen_w, screen_h = self.screen_size
        cond_w, cond_h = self.condition_size
        width = min(cond_w, screen_w)
        height = min(cond_h, screen_h)
        x = max(0, min(cx - width // 2, screen_w - width))
        y = max(0, min(cy - height // 2, screen_h - height))
        region = {"x": int(x), "y": int(y), "w": int(width), "h": int(height)}
        try:
            baseline = self._sample_baseline(region)
        except Exception as exc:
            raise RecorderError("采样失败: %s" % exc) from exc
        step = model.make_wait_region_step(
            region, baseline, mode="match", comment="鼠标位置条件 (%d, %d)" % (cx, cy)
        )
        self.steps.append(step)
        # 等待条件插入后，后续操作与插入前的间隔清零，不写进 delay_ms
        self.last_step_time = None
        self._last_click = None
        self._wheel_remainder = 0
        return copy.deepcopy(step)

    def get_steps(self) -> List[Dict[str, Any]]:
        return copy.deepcopy(self.steps)

    def finish(self) -> List[Dict[str, Any]]:
        self._pending_press = None
        self._pressed_vks.clear()
        self._modifier_vks = []
        self._suppress_mode = False
        self._last_click = None
        self._wheel_remainder = 0
        return self.get_steps()

    # ---------- 内部工具 ----------
    def _sample_baseline(self, region: Dict[str, int]) -> List[List[str]]:
        if self._baseline_sampler is not None:
            return self._baseline_sampler(region)
        # 延迟导入，避免录制模块在导入期强依赖 vision.py
        import vision

        return vision.sample_baseline(region)

    @staticmethod
    def _distance(ax: int, ay: int, bx: int, by: int) -> int:
        return max(abs(int(ax) - int(bx)), abs(int(ay) - int(by)))

    def _apply_delay(self, step: Dict[str, Any], trigger_time: float) -> int:
        delay_ms = 0
        if self.last_step_time is not None:
            delay_ms = int(round((float(trigger_time) - self.last_step_time) * 1000.0))
            if delay_ms < 0:
                delay_ms = 0
        if delay_ms > 0:
            step["delay_ms"] = delay_ms
        return delay_ms

    # ---------- 键盘 ----------
    def _handle_key_down(self, event: Dict[str, Any]) -> None:
        vk = int(event.get("vk", 0))
        time_value = float(event.get("time", 0.0))
        if vk in winapi.MODIFIER_FAMILY:
            if vk not in self._pressed_vks:
                self._pressed_vks.add(vk)
                self._modifier_vks.append(vk)
            return
        if vk in self._pressed_vks:
            return  # 自动重复的 key_down 不重复成步
        self._pressed_vks.add(vk)
        if self._suppress_mode:
            return
        families = frozenset(
            winapi.MODIFIER_FAMILY[modifier]
            for modifier in self._modifier_vks
            if modifier in winapi.MODIFIER_FAMILY
        )
        if (families, vk) in self.hotkey_signatures:
            # 热键自身不进录制，且要等到所有按下的键都抬起才恢复
            self._suppress_mode = True
            return
        keys = winapi.format_key_combo(self._modifier_vks, vk)
        if keys is None:
            return  # 未知主键无法表达成步骤
        step: Dict[str, Any] = {"type": "key", "keys": keys}
        self._apply_delay(step, time_value)
        self.steps.append(step)
        self.last_step_time = time_value
        self._last_click = None
        self._wheel_remainder = 0

    def _handle_key_up(self, event: Dict[str, Any]) -> None:
        vk = int(event.get("vk", 0))
        self._pressed_vks.discard(vk)
        if vk in self._modifier_vks:
            self._modifier_vks = [modifier for modifier in self._modifier_vks if modifier != vk]
        if not self._pressed_vks:
            self._suppress_mode = False
            self._modifier_vks = []

    # ---------- 鼠标 ----------
    def _current_modifiers(self) -> str:
        """当前按住修饰键的规范串（如 "ctrl+shift"）；没有则返回空串。"""
        if not self._modifier_vks:
            return ""
        return winapi.format_modifiers(self._modifier_vks)

    def _handle_mouse_down(self, event: Dict[str, Any]) -> None:
        self._pending_press = {
            "button": event.get("button", "left"),
            "x": int(event.get("x", 0)),
            "y": int(event.get("y", 0)),
            "time": float(event.get("time", 0.0)),
            "moved": False,
            "modifiers": self._current_modifiers(),
        }

    def _handle_mouse_move(self, event: Dict[str, Any]) -> None:
        x = int(event.get("x", 0))
        y = int(event.get("y", 0))
        time_value = float(event.get("time", 0.0))
        press = self._pending_press
        if press is not None:
            if not press["moved"] and self._distance(x, y, press["x"], press["y"]) >= DRAG_THRESHOLD:
                press["moved"] = True
            return
        if not self.mouse_path:
            return
        if self._last_move_point is not None:
            if self._distance(x, y, self._last_move_point[0], self._last_move_point[1]) < MOUSE_MOVE_STEP_DISTANCE:
                return
        step: Dict[str, Any] = {"type": "mouse_move", "x": x, "y": y}
        self._apply_delay(step, time_value)
        self.steps.append(step)
        self.last_step_time = time_value
        self._last_move_point = (x, y)
        self._last_click = None

    def _handle_mouse_up(self, event: Dict[str, Any]) -> None:
        press = self._pending_press
        if press is None:
            return
        button = event.get("button", "left")
        if button != press["button"]:
            return
        self._pending_press = None
        press_x, press_y = int(press["x"]), int(press["y"])
        press_time = float(press["time"])
        press_modifiers = press.get("modifiers", "")
        up_x = int(event.get("x", press_x))
        up_y = int(event.get("y", press_y))
        up_time = float(event.get("time", press_time))

        if press["moved"] or self._distance(up_x, up_y, press_x, press_y) >= DRAG_THRESHOLD:
            duration_ms = max(0, int(round((up_time - press_time) * 1000.0)))
            step: Dict[str, Any] = {
                "type": "drag",
                "x": press_x,
                "y": press_y,
                "to_x": up_x,
                "to_y": up_y,
                "duration_ms": duration_ms,
            }
            if button != "left":
                step["button"] = button
            if press_modifiers:
                step["modifiers"] = press_modifiers
            self._apply_delay(step, press_time)
            self.steps.append(step)
            self.last_step_time = up_time
            self._last_click = None
            self._wheel_remainder = 0
            self._last_move_point = (up_x, up_y)
            return

        last_click = self._last_click
        if last_click is not None and self._is_double_click(
            last_click, button, press_x, press_y, press_time, press_modifiers
        ):
            last_click["step"]["count"] = 2
            last_click["count"] = 2
            last_click["time"] = press_time
            self.last_step_time = up_time
            self._last_move_point = (up_x, up_y)
            return

        step = {"type": "click", "x": press_x, "y": press_y}
        if button != "left":
            step["button"] = button
        if press_modifiers:
            step["modifiers"] = press_modifiers
        self._apply_delay(step, press_time)
        self.steps.append(step)
        self.last_step_time = up_time
        self._last_click = {
            "button": button,
            "x": press_x,
            "y": press_y,
            "time": press_time,
            "count": 1,
            "modifiers": press_modifiers,
            "step": step,
        }
        self._last_move_point = (up_x, up_y)

    def _is_double_click(
        self,
        last_click: Dict[str, Any],
        button: str,
        press_x: int,
        press_y: int,
        press_time: float,
        modifiers: str = "",
    ) -> bool:
        if last_click["button"] != button or last_click["count"] != 1:
            return False
        if last_click.get("modifiers", "") != modifiers:
            # 修饰键不同（如先普通单击再 Ctrl+单击）不能合并成双击
            return False
        double_click_seconds = winapi.get_double_click_time() / 1000.0
        if press_time - last_click["time"] > double_click_seconds:
            return False
        return (
            self._distance(press_x, press_y, last_click["x"], last_click["y"]) <= DOUBLE_CLICK_DISTANCE
        )

    # ---------- 滚轮 ----------
    def _handle_wheel(self, event: Dict[str, Any]) -> None:
        delta = int(event.get("delta", 0))
        time_value = float(event.get("time", 0.0))
        self._wheel_remainder += delta
        # 向零取整：-60 不能变成 -1 格
        dy = int(self._wheel_remainder / 120)
        self._wheel_remainder -= dy * 120
        if dy == 0:
            return
        step: Dict[str, Any] = {"type": "scroll", "dy": dy}
        self._apply_delay(step, time_value)
        self.steps.append(step)
        self.last_step_time = time_value
        self._last_click = None


_MOUSE_BUTTON_MESSAGES = {
    winapi.WM_LBUTTONDOWN: ("mouse_down", "left"),
    winapi.WM_LBUTTONUP: ("mouse_up", "left"),
    winapi.WM_RBUTTONDOWN: ("mouse_down", "right"),
    winapi.WM_RBUTTONUP: ("mouse_up", "right"),
    winapi.WM_MBUTTONDOWN: ("mouse_down", "middle"),
    winapi.WM_MBUTTONUP: ("mouse_up", "middle"),
}


class Recorder:
    """在后台线程安装 WH_KEYBOARD_LL / WH_MOUSE_LL 并泵消息录制事件。"""

    def __init__(
        self,
        config: Dict[str, Any],
        on_change: Optional[Callable[[], None]] = None,
        baseline_sampler: Optional[Callable[[Dict[str, int]], List[List[str]]]] = None,
    ):
        config = config if isinstance(config, dict) else {}
        record_section = config.get("record")
        if not isinstance(record_section, dict):
            record_section = {}
        mouse_path = str(record_section.get("mouse_path", "0")).strip() == "1"
        condition_size = model.parse_condition_size(record_section.get("condition_size", "40x40"))
        hotkey_signatures = hotkey_signatures_from_config(config)
        self._builder = StepBuilder(
            mouse_path=mouse_path,
            hotkey_signatures=hotkey_signatures,
            condition_size=condition_size,
            baseline_sampler=baseline_sampler,
        )
        self._on_change = on_change
        self.last_error: Optional[str] = None
        self._lock = threading.Lock()
        self._queue: "queue.Queue[Tuple[str, Any]]" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._ready = threading.Event()
        self._start_error: Optional[str] = None
        self._hook_keyboard = 0
        self._hook_mouse = 0
        # 回调对象必须持有引用，否则会被 GC 回收导致钩子回调野指针
        self._keyboard_proc = winapi.HOOKPROC(self._on_keyboard_hook)
        self._mouse_proc = winapi.HOOKPROC(self._on_mouse_hook)

    # ---------- 公共接口 ----------
    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event = threading.Event()
        self._ready = threading.Event()
        self._start_error = None
        self._drain_queue_discard()
        thread = threading.Thread(target=self._run, name="RecorderHook")
        thread.daemon = True
        self._thread = thread
        thread.start()
        if not self._ready.wait(5.0):
            self._stop_event.set()
            raise RecorderError("录制线程启动超时")
        if self._start_error:
            if thread.is_alive():
                thread.join(2.0)
            raise RecorderError(self._start_error)

    def stop(self) -> List[Dict[str, Any]]:
        self._stop_event.set()
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(2.0)
        # 正常情况下线程退出前已经卸钩；这里兜底处理线程未运行（如 start 失败）的情况
        self._unhook_remaining()
        self._drain_queue()
        with self._lock:
            # 与 StepBuilder.finish 一致：录制结束时丢弃未完成的按下状态，返回步骤深拷贝
            return self._builder.finish()

    def request_insert_wait_at_cursor(self) -> None:
        thread = self._thread
        if thread is None or not thread.is_alive() or self._stop_event.is_set():
            return
        self._queue.put(("insert_wait", None))

    def get_steps(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._builder.get_steps()

    # ---------- 钩子回调（只做注入过滤与入队） ----------
    def _on_keyboard_hook(self, code, wparam, lparam):
        hook = self._hook_keyboard
        try:
            if code == winapi.HC_ACTION:
                info = ctypes.cast(lparam, ctypes.POINTER(winapi.KBDLLHOOKSTRUCT)).contents
                if not (int(info.flags) & winapi.LLKHF_INJECTED):
                    message = int(wparam)
                    if message in (winapi.WM_KEYDOWN, winapi.WM_SYSKEYDOWN):
                        kind = "key_down"
                    elif message in (winapi.WM_KEYUP, winapi.WM_SYSKEYUP):
                        kind = "key_up"
                    else:
                        kind = None
                    if kind is not None:
                        self._queue.put_nowait((
                            "event",
                            {
                                "kind": kind,
                                "vk": int(info.vkCode),
                                "scan": int(info.scanCode),
                                "extended": bool(int(info.flags) & winapi.LLKHF_EXTENDED),
                                "time": time.monotonic(),
                            },
                        ))
        except Exception:
            pass
        return winapi.call_next_hook(hook, code, wparam, lparam)

    def _on_mouse_hook(self, code, wparam, lparam):
        hook = self._hook_mouse
        try:
            if code == winapi.HC_ACTION:
                info = ctypes.cast(lparam, ctypes.POINTER(winapi.MSLLHOOKSTRUCT)).contents
                if not (int(info.flags) & winapi.LLMHF_INJECTED):
                    message = int(wparam)
                    event = None
                    if message == winapi.WM_MOUSEMOVE:
                        event = {
                            "kind": "mouse_move",
                            "x": int(info.pt.x),
                            "y": int(info.pt.y),
                            "time": time.monotonic(),
                        }
                    elif message == winapi.WM_MOUSEWHEEL:
                        delta = ctypes.c_short((int(info.mouseData) >> 16) & 0xFFFF).value
                        event = {
                            "kind": "wheel",
                            "delta": int(delta),
                            "x": int(info.pt.x),
                            "y": int(info.pt.y),
                            "time": time.monotonic(),
                        }
                    else:
                        mapping = _MOUSE_BUTTON_MESSAGES.get(message)
                        if mapping is not None:
                            kind, button = mapping
                            event = {
                                "kind": kind,
                                "button": button,
                                "x": int(info.pt.x),
                                "y": int(info.pt.y),
                                "time": time.monotonic(),
                            }
                    if event is not None:
                        self._queue.put_nowait(("event", event))
        except Exception:
            pass
        return winapi.call_next_hook(hook, code, wparam, lparam)

    # ---------- 线程主循环 ----------
    def _run(self) -> None:
        keyboard_hook = 0
        mouse_hook = 0
        try:
            winapi.create_thread_message_queue()
        except Exception as exc:
            self._start_error = "创建线程消息队列失败: %s" % exc
            self._ready.set()
            return
        try:
            keyboard_hook = int(winapi.set_windows_hook(winapi.WH_KEYBOARD_LL, self._keyboard_proc) or 0)
            mouse_hook = int(winapi.set_windows_hook(winapi.WH_MOUSE_LL, self._mouse_proc) or 0)
            if not keyboard_hook or not mouse_hook:
                error_code = ctypes.get_last_error()
                self._start_error = "安装低级钩子失败（键盘钩子=%s，鼠标钩子=%s，GetLastError=%d）" % (
                    bool(keyboard_hook), bool(mouse_hook), error_code,
                )
        except Exception as exc:
            self._start_error = "安装低级钩子失败: %s" % exc
        if self._start_error:
            if keyboard_hook:
                try:
                    winapi.unhook_windows_hook(keyboard_hook)
                except Exception:
                    pass
            if mouse_hook:
                try:
                    winapi.unhook_windows_hook(mouse_hook)
                except Exception:
                    pass
            self._ready.set()
            return
        self._hook_keyboard = keyboard_hook
        self._hook_mouse = mouse_hook
        self._ready.set()
        try:
            while not self._stop_event.is_set():
                try:
                    self._pump_messages()
                    self._drain_queue()
                except Exception as exc:
                    try:
                        sys.stderr.write("录制线程异常: %s\n" % exc)
                    except Exception:
                        pass
                if not self._stop_event.is_set():
                    time.sleep(0.002)
        finally:
            self._drain_queue()
            self._unhook_remaining()

    def _pump_messages(self) -> None:
        while True:
            message = winapi.peek_message(True)
            if message is None:
                return
            if int(message.message) == winapi.WM_QUIT:
                self._stop_event.set()
                return
            winapi.translate_dispatch(message)

    def _drain_queue(self) -> None:
        while True:
            try:
                kind, payload = self._queue.get_nowait()
            except queue.Empty:
                return
            if kind == "event":
                with self._lock:
                    try:
                        self._builder.handle_event(payload)
                    except Exception:
                        pass
            elif kind == "insert_wait":
                error: Optional[str] = None
                try:
                    with self._lock:
                        self._builder.insert_wait_here()
                except Exception as exc:
                    error = str(exc) or exc.__class__.__name__
                self.last_error = error
                self._notify_change()

    def _drain_queue_discard(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def _notify_change(self) -> None:
        callback = self._on_change
        if callback is None:
            return
        try:
            callback()
        except Exception:
            pass

    def _unhook_remaining(self) -> None:
        for attribute in ("_hook_keyboard", "_hook_mouse"):
            handle = int(getattr(self, attribute, 0) or 0)
            if not handle:
                continue
            setattr(self, attribute, 0)
            try:
                winapi.unhook_windows_hook(handle)
            except Exception:
                pass
