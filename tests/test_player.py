# -*- coding: utf-8 -*-
"""player.py 的集成测试：真实 Tk 测试窗口 + 工作线程回放。"""
import copy
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import model  # noqa: E402
import player  # noqa: E402
import vision  # noqa: E402
import winapi  # noqa: E402

WINDOW_X = 400
WINDOW_Y = 250
BASELINE_COLOR = "#2F6FEB"
WRONG_COLOR = "#FF0000"


def pump(root, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update()
        time.sleep(0.01)


def make_flow(steps, speed=1.0, loops=1, loop_interval_ms=0):
    return {
        "format": "macro-flow",
        "version": 1,
        "meta": {
            "name": "player_test",
            "created": "2026-12-21T17:00:00+08:00",
            "screen": {"width": 1920, "height": 1080},
        },
        "settings": {"speed": speed, "loops": loops, "loop_interval_ms": loop_interval_ms},
        "steps": steps,
    }


def run_with_ui(
    root,
    flow,
    timeout=15.0,
    start_index=0,
    logger=None,
    on_step=None,
    stop_event=None,
    on_loop_tick=None,
    on_loop=None,
):
    """在后台线程执行 play_flow，主线程负责泵 Tk 事件循环。"""
    if stop_event is None:
        stop_event = threading.Event()
    outcome = {"done": False}

    def worker():
        try:
            outcome["result"] = player.play_flow(
                flow,
                stop_event,
                logger=logger,
                on_step=on_step,
                start_index=start_index,
                on_loop=on_loop,
            )
        except BaseException as exc:  # pragma: no cover - 失败时交回主线程
            outcome["error"] = exc
        finally:
            outcome["done"] = True

    thread = threading.Thread(target=worker)
    thread.daemon = True
    thread.start()
    deadline = time.time() + timeout
    while not outcome.get("done") and time.time() < deadline:
        root.update()
        if on_loop_tick is not None:
            on_loop_tick()
        time.sleep(0.01)
    root.update()
    thread.join(2.0)
    if "error" in outcome:
        raise outcome["error"]
    if "result" not in outcome:
        raise AssertionError("play_flow 未在 %.1f 秒内返回" % timeout)
    return outcome["result"]


def run_with_abort(root, flow, abort_after_s, timeout=10.0, on_loop_tick=None):
    """启动回放，在 abort_after_s 后置位 stop_event，返回 (result, 中止响应毫秒, on_step 事件)。"""
    stop_event = threading.Event()
    events = []
    outcome = {"done": False}

    def worker():
        try:
            outcome["result"] = player.play_flow(
                flow,
                stop_event,
                on_step=lambda *args: events.append(args),
            )
        except BaseException as exc:  # pragma: no cover
            outcome["error"] = exc
        finally:
            outcome["done"] = True

    thread = threading.Thread(target=worker)
    thread.daemon = True
    thread.start()
    started = time.monotonic()
    stop_set_at = None
    deadline = time.monotonic() + timeout
    while not outcome.get("done") and time.monotonic() < deadline:
        if stop_set_at is None and time.monotonic() - started >= abort_after_s:
            stop_event.set()
            stop_set_at = time.monotonic()
        root.update()
        if on_loop_tick is not None:
            on_loop_tick()
        time.sleep(0.01)
    finished_at = time.monotonic()
    if stop_set_at is None:
        stop_set_at = finished_at
    root.update()
    thread.join(2.0)
    if "error" in outcome:
        raise outcome["error"]
    if "result" not in outcome:
        raise AssertionError("play_flow 未在 %.1f 秒内返回" % timeout)
    return outcome["result"], (finished_at - stop_set_at) * 1000.0, events


def make_plain_root(color="#202020"):
    import tkinter as tk

    winapi.set_dpi_aware()
    root = tk.Tk()
    root.title("player_plain_test")
    root.attributes("-topmost", True)
    root.geometry("260x160+%d+%d" % (WINDOW_X, WINDOW_Y))
    root.configure(bg=color)
    root.update()
    time.sleep(0.3)
    root.update()
    return root


def make_canvas_window(width=420, height=300):
    import tkinter as tk

    winapi.set_dpi_aware()
    root = tk.Tk()
    root.title("player_mouse_test")
    root.attributes("-topmost", True)
    root.geometry("%dx%d+%d+%d" % (width, height, WINDOW_X, WINDOW_Y))
    canvas = tk.Canvas(root, bg="#FFFFFF", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    root.update()
    time.sleep(0.4)
    root.update()
    return root, canvas


def canvas_point(canvas, fx=0.5, fy=0.5):
    x = canvas.winfo_rootx() + int(canvas.winfo_width() * fx)
    y = canvas.winfo_rooty() + int(canvas.winfo_height() * fy)
    return x, y


def make_entry_window():
    import tkinter as tk

    winapi.set_dpi_aware()
    root = tk.Tk()
    root.title("player_keyboard_test")
    root.attributes("-topmost", True)
    root.geometry("380x180+%d+%d" % (WINDOW_X, WINDOW_Y))
    entry1 = tk.Entry(root, font=("Tahoma", 12))
    entry2 = tk.Entry(root, font=("Tahoma", 12))
    entry1.pack(fill="x", padx=10, pady=10)
    entry2.pack(fill="x", padx=10, pady=10)
    root.update()
    time.sleep(0.4)
    root.update()
    return root, entry1, entry2


def widget_center(widget):
    x = widget.winfo_rootx() + widget.winfo_width() // 2
    y = widget.winfo_rooty() + widget.winfo_height() // 2
    return x, y


def make_color_window(color):
    import tkinter as tk

    winapi.set_dpi_aware()
    root = tk.Tk()
    root.title("player_wait_test")
    root.attributes("-topmost", True)
    root.geometry("320x220+%d+%d" % (WINDOW_X, WINDOW_Y))
    root.configure(bg=color)
    root.update()
    time.sleep(0.4)
    root.update()
    left = root.winfo_rootx()
    top = root.winfo_rooty()
    width = root.winfo_width()
    height = root.winfo_height()
    region = {
        "x": left + (width - 80) // 2,
        "y": top + (height - 60) // 2,
        "w": 80,
        "h": 60,
    }
    return root, region


def make_wait_step(region, baseline, mode="match", **overrides):
    step = model.make_wait_region_step(region, baseline, mode=mode)
    step.update({"stable_hits": 2, "poll_ms": 10, "timeout_ms": 2000, "on_timeout": "fail"})
    step.update(overrides)
    return step


class TestMouse(unittest.TestCase):
    def test_mouse_move_and_click(self):
        root, canvas = make_canvas_window()
        try:
            clicks = []
            canvas.bind("<Button-1>", lambda e: clicks.append((e.x_root, e.y_root)))
            target_x, target_y = canvas_point(canvas)
            events = []
            flow = make_flow([
                {"type": "mouse_move", "x": target_x, "y": target_y},
                {"type": "click", "x": target_x, "y": target_y},
            ])
            result = run_with_ui(
                root, flow, on_step=lambda *args: events.append(args)
            )
            pump(root, 0.25)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 1)
            self.assertEqual(result.total_steps, 2)
            self.assertEqual([e[2] for e in events], ["OK", "OK"])
            cursor = winapi.get_cursor_pos()
            self.assertLessEqual(abs(cursor[0] - target_x), 2)
            self.assertLessEqual(abs(cursor[1] - target_y), 2)
            self.assertTrue(clicks, "未收到左键点击事件")
            self.assertLessEqual(abs(clicks[0][0] - target_x), 2)
            self.assertLessEqual(abs(clicks[0][1] - target_y), 2)
        finally:
            root.destroy()

    def test_double_click_count_two(self):
        root, canvas = make_canvas_window()
        try:
            presses = []
            releases = []
            canvas.bind("<Button-1>", lambda e: presses.append((e.x_root, e.y_root)))
            canvas.bind("<ButtonRelease-1>", lambda e: releases.append((e.x_root, e.y_root)))
            target_x, target_y = canvas_point(canvas)
            flow = make_flow([
                {"type": "click", "x": target_x, "y": target_y, "count": 2},
            ])
            result = run_with_ui(root, flow)
            pump(root, 0.3)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(len(presses), 2, "count=2 应收到两次按下，实际=%r" % (presses,))
            self.assertEqual(len(releases), 2, "count=2 应收到两次抬起，实际=%r" % (releases,))
        finally:
            root.destroy()

    def test_right_click(self):
        root, canvas = make_canvas_window()
        try:
            right_clicks = []
            left_clicks = []
            canvas.bind("<Button-3>", lambda e: right_clicks.append((e.x_root, e.y_root)))
            canvas.bind("<Button-1>", lambda e: left_clicks.append((e.x_root, e.y_root)))
            target_x, target_y = canvas_point(canvas)
            flow = make_flow([
                {"type": "click", "x": target_x, "y": target_y, "button": "right"},
            ])
            result = run_with_ui(root, flow)
            pump(root, 0.25)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(len(right_clicks), 1, "右键点击未触发 Button-3")
            self.assertEqual(left_clicks, [])
            self.assertLessEqual(abs(right_clicks[0][0] - target_x), 2)
            self.assertLessEqual(abs(right_clicks[0][1] - target_y), 2)
        finally:
            root.destroy()

    def test_click_without_coordinates_uses_current_position(self):
        root, canvas = make_canvas_window()
        try:
            clicks = []
            canvas.bind("<Button-1>", lambda e: clicks.append((e.x_root, e.y_root)))
            target_x, target_y = canvas_point(canvas, 0.4, 0.6)
            flow = make_flow([
                {"type": "mouse_move", "x": target_x, "y": target_y},
                {"type": "click", "delay_ms": 80},
            ])
            result = run_with_ui(root, flow)
            pump(root, 0.25)
            self.assertEqual(result.status, "completed", result.error)
            self.assertTrue(clicks, "省略 x,y 的点击未触发")
            self.assertLessEqual(abs(clicks[0][0] - target_x), 2)
            self.assertLessEqual(abs(clicks[0][1] - target_y), 2)
        finally:
            root.destroy()

    def test_drag(self):
        root, canvas = make_canvas_window()
        try:
            presses = []
            motions = []
            releases = []
            canvas.bind("<Button-1>", lambda e: presses.append((e.x_root, e.y_root)))
            canvas.bind("<B1-Motion>", lambda e: motions.append((e.x_root, e.y_root)))
            canvas.bind("<ButtonRelease-1>", lambda e: releases.append((e.x_root, e.y_root)))
            start_x, start_y = canvas_point(canvas, 0.25, 0.65)
            end_x, end_y = canvas_point(canvas, 0.75, 0.35)
            flow = make_flow([
                {
                    "type": "drag",
                    "x": start_x,
                    "y": start_y,
                    "to_x": end_x,
                    "to_y": end_y,
                    "duration_ms": 200,
                },
            ])
            events = []
            result = run_with_ui(
                root, flow, on_step=lambda *args: events.append(args)
            )
            pump(root, 0.3)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(events[0][2], "OK")
            self.assertTrue(presses, "拖拽未产生按下事件")
            self.assertGreaterEqual(len(motions), 1, "拖拽未产生 B1-Motion")
            self.assertTrue(releases, "拖拽未产生抬起事件")
            self.assertLessEqual(abs(releases[-1][0] - end_x), 2)
            self.assertLessEqual(abs(releases[-1][1] - end_y), 2)
            cursor = winapi.get_cursor_pos()
            self.assertLessEqual(abs(cursor[0] - end_x), 2)
            self.assertLessEqual(abs(cursor[1] - end_y), 2)
        finally:
            root.destroy()

    def test_scroll(self):
        root, canvas = make_canvas_window()
        try:
            wheels = []
            canvas.bind("<MouseWheel>", lambda e: wheels.append(int(e.delta)))
            target_x, target_y = canvas_point(canvas)
            flow = make_flow([
                {"type": "mouse_move", "x": target_x, "y": target_y},
                {"type": "scroll", "dy": 1, "delay_ms": 80},
                {"type": "scroll", "dy": -1, "delay_ms": 80},
            ])
            result = run_with_ui(root, flow)
            pump(root, 0.3)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(wheels, [120, -120], "滚轮增量符号或数值不正确: %r" % (wheels,))
        finally:
            root.destroy()


class TestModifierClicks(unittest.TestCase):
    @staticmethod
    def _run_with_capture(func):
        sent = []

        def fake_send(items):
            sent.extend(items)

        with mock.patch.object(winapi, "send_inputs", side_effect=fake_send):
            result = func()
        return result, sent

    @staticmethod
    def _describe(items):
        events = []
        for item in items:
            if int(item.type) == winapi.INPUT_KEYBOARD:
                events.append(
                    (
                        "key",
                        int(item.ki.wVk),
                        bool(int(item.ki.dwFlags) & winapi.KEYEVENTF_KEYUP),
                    )
                )
            else:
                flags = int(item.mi.dwFlags) & ~winapi.MOUSEEVENTF_ABSOLUTE
                events.append(("mouse", flags))
        return events

    def test_click_with_ctrl_presses_and_releases_modifier(self):
        step = {"type": "click", "x": 10, "y": 20, "modifiers": "ctrl"}
        result, sent = self._run_with_capture(
            lambda: player._do_click(step, threading.Event(), (1920, 1080))
        )
        self.assertEqual(result[0], "OK")
        events = self._describe(sent)
        self.assertEqual(
            events,
            [
                ("mouse", winapi.MOUSEEVENTF_MOVE),
                ("key", winapi.VK_CONTROL, False),
                ("mouse", winapi.MOUSEEVENTF_LEFTDOWN),
                ("mouse", winapi.MOUSEEVENTF_LEFTUP),
                ("key", winapi.VK_CONTROL, True),
            ],
        )

    def test_double_click_with_ctrl_keeps_modifier_held(self):
        step = {
            "type": "click",
            "x": 10,
            "y": 20,
            "count": 2,
            "modifiers": "ctrl+shift",
        }
        result, sent = self._run_with_capture(
            lambda: player._do_click(step, threading.Event(), (1920, 1080))
        )
        self.assertEqual(result[0], "OK")
        events = self._describe(sent)
        self.assertEqual(
            events[0], ("mouse", winapi.MOUSEEVENTF_MOVE)
        )
        self.assertEqual(events[1], ("key", winapi.VK_CONTROL, False))
        self.assertEqual(events[2], ("key", winapi.VK_SHIFT, False))
        self.assertEqual(
            events[-2:],
            [("key", winapi.VK_SHIFT, True), ("key", winapi.VK_CONTROL, True)],
        )
        downs = [event for event in events if event == ("mouse", winapi.MOUSEEVENTF_LEFTDOWN)]
        self.assertEqual(len(downs), 2)

    def test_drag_with_modifiers_presses_before_and_releases_after(self):
        step = {
            "type": "drag",
            "x": 10,
            "y": 20,
            "to_x": 40,
            "to_y": 50,
            "duration_ms": 0,
            "modifiers": "alt",
        }
        result, sent = self._run_with_capture(
            lambda: player._do_drag(step, threading.Event(), 1.0, (1920, 1080))
        )
        self.assertEqual(result[0], "OK")
        events = self._describe(sent)
        self.assertEqual(events[0], ("mouse", winapi.MOUSEEVENTF_MOVE))
        self.assertEqual(events[1], ("key", winapi.VK_MENU, False))
        self.assertEqual(events[2], ("mouse", winapi.MOUSEEVENTF_LEFTDOWN))
        self.assertEqual(events[-2], ("mouse", winapi.MOUSEEVENTF_LEFTUP))
        self.assertEqual(events[-1], ("key", winapi.VK_MENU, True))

    def test_click_aborted_before_start_sends_nothing(self):
        stop_event = threading.Event()
        stop_event.set()
        step = {"type": "click", "x": 10, "y": 20, "modifiers": "ctrl"}
        result, sent = self._run_with_capture(
            lambda: player._do_click(step, stop_event, (1920, 1080))
        )
        self.assertEqual(result[0], "ABORTED")
        self.assertEqual(
            [event for event in self._describe(sent) if event[0] == "key"], []
        )

    def test_modifiers_released_when_mouse_button_fails(self):
        sent = []
        calls = {"mouse_down": 0}

        def fake_send(items):
            for item in items:
                if int(item.type) == winapi.INPUT_MOUSE:
                    flags = int(item.mi.dwFlags) & ~winapi.MOUSEEVENTF_ABSOLUTE
                    if flags == winapi.MOUSEEVENTF_LEFTDOWN:
                        calls["mouse_down"] += 1
                        if calls["mouse_down"] == 1:
                            raise OSError("模拟发送失败")
            sent.extend(items)

        step = {"type": "click", "x": 10, "y": 20, "modifiers": "ctrl"}
        with mock.patch.object(winapi, "send_inputs", side_effect=fake_send):
            with self.assertRaises(OSError):
                player._do_click(step, threading.Event(), (1920, 1080))
        events = self._describe(sent)
        self.assertIn(("key", winapi.VK_CONTROL, False), events)
        self.assertEqual(events[-1], ("key", winapi.VK_CONTROL, True))

    def test_click_without_modifiers_has_no_key_events(self):
        step = {"type": "click", "x": 10, "y": 20}
        result, sent = self._run_with_capture(
            lambda: player._do_click(step, threading.Event(), (1920, 1080))
        )
        self.assertEqual(result[0], "OK")
        events = self._describe(sent)
        self.assertEqual([event for event in events if event[0] == "key"], [])
        self.assertEqual(
            events,
            [
                ("mouse", winapi.MOUSEEVENTF_MOVE),
                ("mouse", winapi.MOUSEEVENTF_LEFTDOWN),
                ("mouse", winapi.MOUSEEVENTF_LEFTUP),
            ],
        )


class TestKeyboard(unittest.TestCase):
    def test_copy_paste_with_tab(self):
        root, entry1, entry2 = make_entry_window()
        try:
            entry1.insert(0, "hello")
            root.update()
            target_x, target_y = widget_center(entry1)
            flow = make_flow([
                {"type": "click", "x": target_x, "y": target_y},
                {"type": "key", "keys": "ctrl+a", "delay_ms": 150},
                {"type": "key", "keys": "ctrl+c", "delay_ms": 100},
                {"type": "key", "keys": "tab", "delay_ms": 100},
                {"type": "key", "keys": "ctrl+v", "delay_ms": 150},
            ])
            result = run_with_ui(root, flow)
            pump(root, 0.3)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(entry2.get(), "hello")
        finally:
            root.destroy()

    def test_text_unicode(self):
        root, entry1, entry2 = make_entry_window()
        try:
            target_x, target_y = widget_center(entry1)
            flow = make_flow([
                {"type": "click", "x": target_x, "y": target_y},
                {"type": "text", "text": "你好AB", "delay_ms": 150},
            ])
            result = run_with_ui(root, flow)
            pump(root, 0.3)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(entry1.get(), "你好AB")
        finally:
            root.destroy()

    def test_arrow_key_and_down_up_actions(self):
        root, entry1, entry2 = make_entry_window()
        try:
            seen_keys = []
            root.bind_all("<Key>", lambda e: seen_keys.append(e.keysym))
            target_x, target_y = widget_center(entry1)
            flow = make_flow([
                {"type": "click", "x": target_x, "y": target_y},
                {"type": "key", "keys": "down", "delay_ms": 150},
                {"type": "key", "keys": "ctrl+c", "action": "down", "delay_ms": 100},
                {"type": "key", "keys": "ctrl+c", "action": "up", "delay_ms": 80},
            ])
            events = []
            result = run_with_ui(
                root, flow, on_step=lambda *args: events.append(args)
            )
            pump(root, 0.3)
            self.assertEqual(result.status, "completed", result.error)
            self.assertIn("Down", seen_keys)
            self.assertEqual([e[2] for e in events], ["OK", "OK", "OK", "OK"])
        finally:
            root.destroy()


class TestWaitRegion(unittest.TestCase):
    def test_match_succeeds_after_color_change(self):
        root, region = make_color_window(BASELINE_COLOR)
        try:
            baseline = vision.sample_baseline(region)
            for row in baseline:
                self.assertEqual(row, [BASELINE_COLOR] * 5)
            root.configure(bg=WRONG_COLOR)
            root.update()
            time.sleep(0.4)
            root.update()

            step = make_wait_step(
                region, baseline, mode="match", stable_hits=2, poll_ms=10, timeout_ms=2000
            )
            root.after(200, lambda: root.configure(bg=BASELINE_COLOR))
            events = []
            result = run_with_ui(
                root, make_flow([step]), on_step=lambda *args: events.append(args)
            )
            pump(root, 0.2)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(len(events), 1)
            index, step_type, step_result, elapsed_ms, extra = events[0]
            self.assertEqual(index, 0)
            self.assertEqual(step_type, "wait_region")
            self.assertEqual(step_result, "OK")
            self.assertIn("尝试", extra)
            self.assertRegex(extra, r"匹配 \d+/25=\d\.\d\d 尝试 \d+")
            self.assertIn("匹配 25/25", extra)
            self.assertLess(elapsed_ms, 2000.0)
            self.assertLess(result.elapsed_ms, 2500.0)
        finally:
            root.destroy()

    def test_not_match_succeeds_after_color_change(self):
        root, region = make_color_window(BASELINE_COLOR)
        try:
            baseline = vision.sample_baseline(region)
            step = make_wait_step(
                region,
                baseline,
                mode="not_match",
                stable_hits=2,
                poll_ms=10,
                timeout_ms=2000,
            )
            root.after(200, lambda: root.configure(bg=WRONG_COLOR))
            events = []
            result = run_with_ui(
                root, make_flow([step]), on_step=lambda *args: events.append(args)
            )
            pump(root, 0.2)
            self.assertEqual(result.status, "completed", result.error)
            index, step_type, step_result, elapsed_ms, extra = events[0]
            self.assertEqual(step_result, "OK")
            self.assertIn("尝试", extra)
            self.assertRegex(extra, r"匹配 \d+/25=\d\.\d\d 尝试 \d+")
            self.assertIn("匹配 0/25", extra)
            self.assertLess(elapsed_ms, 2000.0)
        finally:
            root.destroy()

    def test_timeout_fail(self):
        root, region = make_color_window(BASELINE_COLOR)
        try:
            baseline = vision.sample_baseline(region)
            root.configure(bg=WRONG_COLOR)
            root.update()
            time.sleep(0.4)
            root.update()
            step = make_wait_step(
                region,
                baseline,
                mode="match",
                stable_hits=2,
                poll_ms=10,
                timeout_ms=120,
                on_timeout="fail",
            )
            flow = make_flow([{"type": "sleep", "ms": 5}, step])
            events = []
            result = run_with_ui(
                root, flow, on_step=lambda *args: events.append(args)
            )
            pump(root, 0.2)
            self.assertEqual(result.status, "failed")
            self.assertEqual(result.failed_step, 1)
            self.assertEqual(result.total_steps, 2)
            self.assertEqual(result.executed_loops, 0)
            self.assertIn("第 2 步", result.error)
            self.assertIn("等待区域", result.error)
            self.assertIn("超时", result.error)
            self.assertIn("最后匹配", result.error)
            self.assertRegex(result.error, r"最后匹配 \d+/25=\d\.\d\d")
            self.assertRegex(result.error, r"^第 2 步（等待区域）超时（最后匹配 \d+/25=\d\.\d\d）$")
            self.assertEqual([e[2] for e in events], ["OK", "TIMEOUT"])
            self.assertIn("尝试", events[1][4])
        finally:
            root.destroy()

    def test_timeout_continue(self):
        root, region = make_color_window(BASELINE_COLOR)
        try:
            baseline = vision.sample_baseline(region)
            root.configure(bg=WRONG_COLOR)
            root.update()
            time.sleep(0.4)
            root.update()
            step = make_wait_step(
                region,
                baseline,
                mode="match",
                stable_hits=2,
                poll_ms=10,
                timeout_ms=120,
                on_timeout="continue",
            )
            flow = make_flow([step, {"type": "sleep", "ms": 20}])
            events = []
            result = run_with_ui(
                root, flow, on_step=lambda *args: events.append(args)
            )
            pump(root, 0.2)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 1)
            self.assertEqual(result.total_steps, 2)
            self.assertEqual([e[2] for e in events], ["TIMEOUT_CONTINUE", "OK"])
            self.assertIn("尝试", events[0][4])
            self.assertIn("匹配 0/25", events[0][4])
        finally:
            root.destroy()


class TestSpeedAndLoops(unittest.TestCase):
    def test_sleep_scaled_by_speed(self):
        root = make_plain_root()
        try:
            flow = make_flow([{"type": "sleep", "ms": 200}], speed=2.0)
            result = run_with_ui(root, flow)
            self.assertEqual(result.status, "completed", result.error)
            # speed=2 时 200ms 应缩放到约 100ms；未缩放会接近 200ms
            self.assertGreaterEqual(result.elapsed_ms, 70.0)
            self.assertLessEqual(result.elapsed_ms, 190.0)
        finally:
            root.destroy()

    def test_loops_and_interval(self):
        root = make_plain_root()
        try:
            steps = [{"type": "sleep", "ms": 20}]
            flow = make_flow(steps, speed=1.0, loops=3, loop_interval_ms=40)
            events = []
            result = run_with_ui(
                root, flow, on_step=lambda *args: events.append(args)
            )
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 3)
            self.assertEqual(result.total_steps, 1)
            self.assertEqual(len(events), 3)
            self.assertEqual([e[0] for e in events], [0, 0, 0])
            self.assertEqual([e[2] for e in events], ["OK", "OK", "OK"])
            # 3×20ms 执行 + 2×40ms 轮间等待 = 约 140ms
            self.assertGreaterEqual(result.elapsed_ms, 100.0)
            self.assertLessEqual(result.elapsed_ms, 1500.0)
        finally:
            root.destroy()

    def test_infinite_loops_aborted_by_stop_event(self):
        root = make_plain_root()
        try:
            flow = make_flow([{"type": "sleep", "ms": 20}], loops=0)
            result, latency_ms, events = run_with_abort(root, flow, 0.25)
            self.assertEqual(result.status, "aborted")
            self.assertGreaterEqual(result.executed_loops, 1)
            self.assertIsNone(result.failed_step)
            self.assertIsNone(result.error)
            self.assertLess(latency_ms, 300.0)
            self.assertGreaterEqual(result.elapsed_ms, 150.0)
            self.assertTrue(events)
        finally:
            root.destroy()

    def test_on_loop_called_once_per_loop(self):
        root = make_plain_root()
        try:
            flow = make_flow([{"type": "sleep", "ms": 5}], loops=2)
            loops = []
            result = run_with_ui(root, flow, on_loop=loops.append)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 2)
            self.assertEqual(loops, [1, 2])
        finally:
            root.destroy()

    def test_on_loop_not_called_when_aborted_before_first_loop(self):
        root = make_plain_root()
        try:
            flow = make_flow([{"type": "sleep", "ms": 5}], loops=0)
            stop_event = threading.Event()
            stop_event.set()
            loops = []
            result = run_with_ui(
                root, flow, stop_event=stop_event, on_loop=loops.append
            )
            self.assertEqual(result.status, "aborted")
            self.assertEqual(loops, [])
        finally:
            root.destroy()

    def test_on_loop_exception_does_not_break_playback(self):
        def broken_on_loop(executed_loops):
            raise RuntimeError("on_loop boom")

        root = make_plain_root()
        try:
            flow = make_flow([{"type": "sleep", "ms": 5}], loops=2)
            result = run_with_ui(root, flow, on_loop=broken_on_loop)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 2)
        finally:
            root.destroy()

    def test_start_index_skips_earlier_steps(self):
        root = make_plain_root()
        try:
            steps = [{"type": "sleep", "ms": 300}, {"type": "sleep", "ms": 20}]
            events = []
            result = run_with_ui(
                root,
                make_flow(steps),
                start_index=1,
                on_step=lambda *args: events.append(args),
            )
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 1)
            self.assertEqual(result.total_steps, 2)
            self.assertEqual([e[0] for e in events], [1])
            self.assertEqual(events[0][2], "OK")
            self.assertLess(result.elapsed_ms, 150.0)
        finally:
            root.destroy()

    def test_disabled_step_skipped_without_delay(self):
        root = make_plain_root()
        try:
            steps = [
                {"type": "sleep", "ms": 5000, "delay_ms": 500, "enabled": False},
                {"type": "sleep", "ms": 10},
            ]
            events = []
            result = run_with_ui(
                root, make_flow(steps), on_step=lambda *args: events.append(args)
            )
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.executed_loops, 1)
            self.assertEqual(len(events), 2)
            self.assertEqual(events[0][0], 0)
            self.assertEqual(events[0][1], "sleep")
            self.assertEqual(events[0][2], "SKIP")
            self.assertEqual(events[0][3], 0.0)
            self.assertEqual(events[0][4], "")
            self.assertEqual(events[1][2], "OK")
            self.assertGreaterEqual(events[1][3], 5.0)
            self.assertLess(result.elapsed_ms, 400.0)
        finally:
            root.destroy()


class TestAbort(unittest.TestCase):
    def test_sleep_abort_is_prompt(self):
        root = make_plain_root()
        try:
            flow = make_flow([{"type": "sleep", "ms": 3000}])
            result, latency_ms, events = run_with_abort(root, flow, 0.15)
            self.assertEqual(result.status, "aborted")
            self.assertEqual(result.executed_loops, 0)
            self.assertEqual(result.total_steps, 1)
            self.assertIsNone(result.failed_step)
            self.assertIsNone(result.error)
            self.assertLess(latency_ms, 250.0, "中止响应 %.1fms 过慢" % latency_ms)
            self.assertGreaterEqual(result.elapsed_ms, 100.0)
            self.assertLess(result.elapsed_ms, 1500.0)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0][0], 0)
            self.assertEqual(events[0][2], "ABORTED")
        finally:
            root.destroy()

    def test_wait_region_abort_is_prompt(self):
        root, region = make_color_window(BASELINE_COLOR)
        try:
            baseline = vision.sample_baseline(region)
            root.configure(bg=WRONG_COLOR)
            root.update()
            time.sleep(0.4)
            root.update()
            step = make_wait_step(
                region,
                baseline,
                mode="match",
                stable_hits=2,
                poll_ms=50,
                timeout_ms=5000,
                on_timeout="fail",
            )
            result, latency_ms, events = run_with_abort(root, make_flow([step]), 0.15)
            self.assertEqual(result.status, "aborted")
            self.assertEqual(result.executed_loops, 0)
            self.assertIsNone(result.failed_step)
            self.assertLess(latency_ms, 250.0, "中止响应 %.1fms 过慢" % latency_ms)
            self.assertLess(result.elapsed_ms, 1500.0)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0][1], "wait_region")
            self.assertEqual(events[0][2], "ABORTED")
        finally:
            root.destroy()

    def test_drag_abort_is_prompt_and_releases_button(self):
        root, canvas = make_canvas_window()
        try:
            releases = []
            canvas.bind("<ButtonRelease-1>", lambda e: releases.append((e.x_root, e.y_root)))
            start_x, start_y = canvas_point(canvas, 0.25, 0.5)
            end_x, end_y = canvas_point(canvas, 0.85, 0.5)
            flow = make_flow([
                {
                    "type": "drag",
                    "x": start_x,
                    "y": start_y,
                    "to_x": end_x,
                    "to_y": end_y,
                    "duration_ms": 2000,
                },
            ])
            result, latency_ms, events = run_with_abort(root, flow, 0.15)
            pump(root, 0.3)
            self.assertEqual(result.status, "aborted")
            self.assertEqual(result.executed_loops, 0)
            self.assertLess(latency_ms, 300.0, "中止响应 %.1fms 过慢" % latency_ms)
            self.assertLess(result.elapsed_ms, 1500.0)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0][2], "ABORTED")
            # 中止时鼠标不应继续跑到终点，且必须补发抬起
            cursor = winapi.get_cursor_pos()
            self.assertGreater(abs(cursor[0] - end_x), 20, "拖拽中止后光标不应接近终点")
            self.assertTrue(releases, "拖拽中止后未补发按钮抬起")
        finally:
            root.destroy()


class TestLoggingAndCallbacks(unittest.TestCase):
    def test_logger_and_on_step_order(self):
        root = make_plain_root()
        try:
            steps = [
                {"type": "sleep", "ms": 5},
                {"type": "mouse_move", "x": 450, "y": 300},
                {"type": "sleep", "ms": 30, "delay_ms": 40},
            ]
            events = []
            with tempfile.TemporaryDirectory() as tmp:
                log_file = os.path.join(tmp, "macro.log")
                logger = model.RunLogger(log_file)
                try:
                    result = run_with_ui(
                        root,
                        make_flow(steps),
                        logger=logger,
                        on_step=lambda *args: events.append(args),
                    )
                finally:
                    logger.close()
                with open(log_file, "r", encoding="utf-8") as handle:
                    content = handle.read()
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.total_steps, len(steps))
            self.assertIn("步骤 1 固定等待", content)
            self.assertIn("步骤 2 鼠标移动", content)
            self.assertIn("步骤 3 固定等待", content)
            self.assertIn("结果=成功", content)
            self.assertRegex(content, r"步骤 1 固定等待 耗时=\d+\.\d 毫秒 结果=成功")
            self.assertRegex(content, r"步骤 2 鼠标移动 耗时=\d+\.\d 毫秒 结果=成功")
            self.assertEqual([e[0] for e in events], [0, 1, 2])
            self.assertEqual([e[1] for e in events], ["sleep", "mouse_move", "sleep"])
            self.assertEqual([e[2] for e in events], ["OK", "OK", "OK"])
            for event in events:
                self.assertEqual(len(event), 5)
                self.assertIsInstance(event[3], float)
                self.assertIsInstance(event[4], str)
            # 第 3 步耗时 = delay 40ms + sleep 30ms
            self.assertGreaterEqual(events[2][3], 55.0)
        finally:
            root.destroy()

    def test_logger_exception_is_swallowed(self):
        class BrokenLogger:
            def step(self, *args, **kwargs):
                raise RuntimeError("logger boom")

        root = make_plain_root()
        try:
            events = []
            flow = make_flow([{"type": "sleep", "ms": 5}])
            result = run_with_ui(
                root,
                flow,
                logger=BrokenLogger(),
                on_step=lambda *args: events.append(args),
            )
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(len(events), 1)
            self.assertEqual(events[0][2], "OK")
        finally:
            root.destroy()


class TestErrorsAndDefaults(unittest.TestCase):
    def test_step_exception_reports_error_and_logs(self):
        root = make_plain_root()
        try:
            steps = [{"type": "sleep", "ms": 5}, {"type": "text", "text": "hello"}]
            events = []
            with tempfile.TemporaryDirectory() as tmp:
                log_file = os.path.join(tmp, "macro.log")
                logger = model.RunLogger(log_file)
                try:
                    with mock.patch("winapi.send_text", side_effect=RuntimeError("boom")):
                        result = run_with_ui(
                            root,
                            make_flow(steps),
                            logger=logger,
                            on_step=lambda *args: events.append(args),
                        )
                finally:
                    logger.close()
                with open(log_file, "r", encoding="utf-8") as handle:
                    content = handle.read()
            self.assertEqual(result.status, "failed")
            self.assertEqual(result.failed_step, 1)
            self.assertEqual(result.total_steps, 2)
            self.assertEqual(result.executed_loops, 0)
            self.assertIn("第 2 步", result.error)
            self.assertIn("输入文本", result.error)
            self.assertIn("执行失败", result.error)
            self.assertIn("boom", result.error)
            self.assertEqual(result.error, "第 2 步（输入文本）执行失败：boom")
            self.assertEqual([e[2] for e in events], ["OK", "ERROR"])
            self.assertEqual(events[1][4], "boom")
            self.assertIn("结果=失败", content)
            self.assertIn("说明=boom", content)
        finally:
            root.destroy()

    def test_optional_fields_use_model_defaults(self):
        root = make_plain_root()
        try:
            sent_items = []

            def fake_send_inputs(items):
                sent_items.extend(items)

            with mock.patch("winapi.get_screen_size", return_value=(1920, 1080)), \
                    mock.patch("winapi.get_cursor_pos", return_value=(321, 123)), \
                    mock.patch("winapi.send_inputs", side_effect=fake_send_inputs), \
                    mock.patch("winapi.send_key_combo") as fake_key, \
                    mock.patch("winapi.send_text") as fake_text:
                flow = make_flow(
                    [
                        {"type": "mouse_move"},
                        {"type": "click"},
                        {"type": "drag"},
                        {"type": "scroll"},
                        {"type": "key"},
                        {"type": "text"},
                        {"type": "sleep"},
                    ],
                    speed=10.0,
                )
                result = run_with_ui(root, flow)
            self.assertEqual(result.status, "completed", result.error)
            self.assertEqual(result.total_steps, 7)
            # 默认 mouse_move x=0,y=0
            first = sent_items[0]
            self.assertEqual(first.type, winapi.INPUT_MOUSE)
            self.assertEqual(first.mi.dx, 0)
            self.assertEqual(first.mi.dy, 0)
            self.assertTrue(first.mi.dwFlags & winapi.MOUSEEVENTF_MOVE)
            # 默认 click 省略 x,y 时在当前位置按下/抬起，button=left
            click_flags = [item.mi.dwFlags for item in sent_items[1:3]]
            self.assertIn(winapi.MOUSEEVENTF_LEFTDOWN | winapi.MOUSEEVENTF_ABSOLUTE, click_flags)
            self.assertIn(winapi.MOUSEEVENTF_LEFTUP | winapi.MOUSEEVENTF_ABSOLUTE, click_flags)
            # 默认 scroll dy=1 -> wheel delta 120
            wheel_items = [
                item for item in sent_items
                if item.type == winapi.INPUT_MOUSE and (item.mi.dwFlags & winapi.MOUSEEVENTF_WHEEL)
            ]
            self.assertEqual(len(wheel_items), 1)
            self.assertEqual(wheel_items[0].mi.mouseData, 120)
            # 默认 key keys=enter, action=press；默认 text 为空串
            fake_key.assert_called_once_with("enter", "press")
            fake_text.assert_called_once_with("")
            # 默认 drag duration_ms=300 在 speed=10 下约 30ms，默认 sleep ms=100 约 10ms
            self.assertGreaterEqual(result.elapsed_ms, 20.0)
            # Wine/Xvfb 全量套件下偶发 4 秒级调度停顿，这里只做“没有卡死”的宽松上限
            self.assertLessEqual(result.elapsed_ms, 6000.0)
        finally:
            root.destroy()


class TestWaitConditionsAndCallFlow(unittest.TestCase):
    UNIFORM_BASELINE = [["#2F6FEB"] * 5 for _ in range(5)]

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="macro_player_test_")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    @staticmethod
    def make_region_eval(matches):
        hit_count = 25 if matches else 0
        return vision.RegionEvaluation(
            hit_count=hit_count,
            total=25,
            ratio=hit_count / 25.0,
            hits=[bool(matches)] * 25,
            matches_baseline=bool(matches),
            invalid_count=0,
            all_invalid=False,
        )

    def make_conditions_step(
        self, target_flow="", on_match="call_flow", on_timeout="continue"
    ):
        region = {"x": 10, "y": 10, "w": 50, "h": 50}
        condition = model.make_wait_condition(
            region, copy.deepcopy(self.UNIFORM_BASELINE), "match"
        )
        step = model.make_wait_conditions_step(
            [condition], on_match=on_match, target_flow=target_flow
        )
        step.update({"poll_ms": 10, "timeout_ms": 1000, "on_timeout": on_timeout})
        return step

    def make_matched(self, attempts=1):
        return vision.MultiWaitOutcome(
            "matched", 1.0, attempts, [self.make_region_eval(True)]
        )

    def make_timeout(self, attempts=2, matches=False):
        return vision.MultiWaitOutcome(
            "timeout", 100.0, attempts, [self.make_region_eval(matches)]
        )

    def run_flow(
        self, flow, stop_event=None, logger=None, on_step=None, base_dir=None
    ):
        if stop_event is None:
            stop_event = threading.Event()
        with mock.patch("winapi.get_screen_size", return_value=(1920, 1080)):
            return player.play_flow(
                flow,
                stop_event,
                logger=logger,
                on_step=on_step,
                base_dir=base_dir,
            )

    def write_flow(self, relative_path, steps, **kwargs):
        path = os.path.join(self.tmpdir, relative_path)
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        model.save_flow(path, make_flow(steps, **kwargs))
        return path

    def test_stop_playback_terminates_infinite_loops(self):
        log_file = os.path.join(self.tmpdir, "stop.log")
        logger = model.RunLogger(log_file)
        events = []
        flow = make_flow(
            [{"type": "sleep", "ms": 1}, {"type": "stop_playback"}], loops=0
        )
        try:
            started = time.monotonic()
            result = self.run_flow(
                flow, logger=logger, on_step=lambda *args: events.append(args)
            )
            wall_ms = (time.monotonic() - started) * 1000.0
        finally:
            logger.close()
        with open(log_file, "r", encoding="utf-8") as handle:
            content = handle.read()
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.executed_loops, 0)
        self.assertEqual(result.total_steps, 2)
        self.assertIsNone(result.error)
        self.assertIsNone(result.failed_step)
        self.assertLess(wall_ms, 1000.0)
        self.assertEqual([e[2] for e in events], ["OK", "STOPPED"])
        self.assertEqual(events[1][1], "stop_playback")
        self.assertEqual(events[1][4], "终止回放")
        self.assertIn("步骤 2 终止回放", content)
        self.assertIn("结果=已终止", content)
        self.assertIn("说明=终止回放", content)

    def test_wait_conditions_matched_continue(self):
        events = []
        step = self.make_conditions_step("", on_match="continue", on_timeout="continue")
        flow = make_flow([step, {"type": "sleep", "ms": 1}])
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_matched(3)
        ) as fake:
            result = self.run_flow(
                flow, on_step=lambda *args: events.append(args)
            )
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual(fake.call_count, 1)
        self.assertEqual([e[2] for e in events], ["OK", "OK"])
        self.assertEqual(events[0][1], "wait_conditions")
        self.assertEqual(events[0][4], "满足 1/1 项 尝试 3")

    def test_wait_conditions_timeout_fail(self):
        events = []
        step = self.make_conditions_step("", on_match="continue", on_timeout="fail")
        flow = make_flow([step, {"type": "sleep", "ms": 1}])
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_timeout(4)
        ):
            result = self.run_flow(
                flow, on_step=lambda *args: events.append(args)
            )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.failed_step, 0)
        self.assertEqual(result.total_steps, 2)
        self.assertEqual(result.executed_loops, 0)
        self.assertEqual(
            result.error, "第 1 步（多条件等待）超时（最后满足 0/1 项）"
        )
        self.assertEqual([e[2] for e in events], ["TIMEOUT"])
        self.assertEqual(events[0][4], "满足 0/1 项 尝试 4")

    def test_wait_conditions_timeout_continue(self):
        events = []
        step = self.make_conditions_step("", on_match="continue", on_timeout="continue")
        flow = make_flow([step, {"type": "sleep", "ms": 1}])
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_timeout(4)
        ):
            result = self.run_flow(
                flow, on_step=lambda *args: events.append(args)
            )
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual([e[2] for e in events], ["TIMEOUT_CONTINUE", "OK"])
        self.assertEqual(events[0][4], "满足 0/1 项 尝试 4")

    def test_wait_conditions_aborted(self):
        events = []
        flow = make_flow(
            [
                self.make_conditions_step("", on_match="continue", on_timeout="continue"),
                {"type": "sleep", "ms": 1},
            ]
        )
        outcome = vision.MultiWaitOutcome("aborted", 5.0, 1, [None])
        with mock.patch("vision.wait_for_conditions", return_value=outcome):
            result = self.run_flow(
                flow, on_step=lambda *args: events.append(args)
            )
        self.assertEqual(result.status, "aborted")
        self.assertIsNone(result.error)
        self.assertEqual([e[2] for e in events], ["ABORTED"])
        self.assertEqual(events[0][4], "")

    def test_call_flow_relative_nested_and_base_dir(self):
        b_path = self.write_flow(
            "b.macro.json",
            [
                {"type": "sleep", "ms": 1},
                self.make_conditions_step("sub/c.macro.json", "call_flow", "continue"),
            ],
        )
        c_path = self.write_flow(
            os.path.join("sub", "c.macro.json"), [{"type": "sleep", "ms": 1}]
        )
        root_flow = make_flow(
            [self.make_conditions_step("b.macro.json", "call_flow", "continue")]
        )
        log_file = os.path.join(self.tmpdir, "call.log")
        logger = model.RunLogger(log_file)
        events = []
        try:
            with mock.patch(
                "vision.wait_for_conditions", return_value=self.make_matched(1)
            ) as fake:
                result = self.run_flow(
                    root_flow,
                    logger=logger,
                    on_step=lambda *args: events.append(args),
                    base_dir=self.tmpdir,
                )
        finally:
            logger.close()
        with open(log_file, "r", encoding="utf-8") as handle:
            content = handle.read()
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual(result.total_steps, 1)
        self.assertEqual(result.executed_loops, 1)
        self.assertEqual(fake.call_count, 2)
        # 子流程步骤不驱动主窗口 on_step，只回写根层调用步骤
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0][1], "wait_conditions")
        self.assertEqual(events[0][2], "OK")
        self.assertIn("已调用动作流 b.macro.json（1 轮）", events[0][4])
        self.assertIn("开始调用动作流：%s" % os.path.abspath(b_path), content)
        self.assertIn("开始调用动作流：%s" % os.path.abspath(c_path), content)
        self.assertIn(
            "子动作流结束：%s（状态=completed，轮数=1）" % os.path.abspath(b_path),
            content,
        )
        self.assertIn(
            "子动作流结束：%s（状态=completed，轮数=1）" % os.path.abspath(c_path),
            content,
        )
        self.assertIn("步骤 1 固定等待", content)
        self.assertIn("步骤 2 多条件等待", content)

    def test_child_flow_uses_own_settings(self):
        self.write_flow("b.macro.json", [{"type": "sleep", "ms": 1}], loops=2)
        root_flow = make_flow(
            [self.make_conditions_step("b.macro.json", "call_flow", "continue")]
        )
        events = []
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_matched(1)
        ):
            result = self.run_flow(
                root_flow,
                on_step=lambda *args: events.append(args),
                base_dir=self.tmpdir,
            )
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual(result.total_steps, 1)
        self.assertEqual(events[0][2], "OK")
        self.assertIn("已调用动作流 b.macro.json（2 轮）", events[0][4])

    def test_repeated_mid_flow_jumps_until_end(self):
        self.write_flow("c.macro.json", [{"type": "sleep", "ms": 1}])
        self.write_flow(
            "b.macro.json",
            [
                {"type": "sleep", "ms": 1},
                self.make_conditions_step("c.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ],
        )
        root_flow = make_flow(
            [
                self.make_conditions_step("b.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
                self.make_conditions_step("b.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ]
        )
        events = []
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_matched(1)
        ) as fake:
            result = self.run_flow(
                root_flow,
                on_step=lambda *args: events.append(args),
                base_dir=self.tmpdir,
            )
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual(result.total_steps, 4)
        self.assertEqual(result.executed_loops, 1)
        self.assertEqual(fake.call_count, 4)
        self.assertEqual([e[0] for e in events], [0, 1, 2, 3])
        self.assertEqual([e[2] for e in events], ["OK", "OK", "OK", "OK"])
        self.assertEqual(events[0][1], "wait_conditions")
        self.assertEqual(events[2][1], "wait_conditions")
        self.assertIn("已调用动作流 b.macro.json（1 轮）", events[0][4])
        self.assertIn("已调用动作流 b.macro.json（1 轮）", events[2][4])

    def test_mutual_call_flow_terminates(self):
        self.write_flow(
            "b.macro.json",
            [
                {"type": "sleep", "ms": 1},
                self.make_conditions_step("c.macro.json", "call_flow", "continue"),
            ],
        )
        self.write_flow(
            "c.macro.json",
            [
                {"type": "sleep", "ms": 1},
                self.make_conditions_step("b.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ],
        )
        root_flow = make_flow(
            [self.make_conditions_step("b.macro.json", "call_flow", "continue")]
        )
        events = []
        outcomes = [
            self.make_matched(1),
            self.make_matched(1),
            self.make_matched(1),
            self.make_timeout(2),
        ]
        with mock.patch("vision.wait_for_conditions", side_effect=outcomes) as fake:
            result = self.run_flow(
                root_flow,
                on_step=lambda *args: events.append(args),
                base_dir=self.tmpdir,
            )
        self.assertEqual(result.status, "completed", result.error)
        self.assertEqual(result.total_steps, 1)
        self.assertEqual(fake.call_count, 4)
        self.assertEqual([e[2] for e in events], ["OK"])

    def test_nested_failure_propagates(self):
        self.write_flow("c.macro.json", [{"type": "text", "text": "x"}])
        self.write_flow(
            "b.macro.json",
            [
                self.make_conditions_step("c.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ],
        )
        root_flow = make_flow(
            [
                self.make_conditions_step("b.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ]
        )
        events = []
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_matched(1)
        ), mock.patch("winapi.send_text", side_effect=RuntimeError("boom")):
            result = self.run_flow(
                root_flow,
                on_step=lambda *args: events.append(args),
                base_dir=self.tmpdir,
            )
        inner = "第 1 步（输入文本）执行失败：boom"
        middle = "第 1 步（多条件等待）调用动作流失败：" + inner
        expected = "第 1 步（多条件等待）调用动作流失败：" + middle
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.failed_step, 0)
        self.assertEqual(result.executed_loops, 0)
        self.assertEqual(result.error, expected)
        self.assertEqual([e[2] for e in events], ["ERROR"])
        self.assertEqual(events[0][0], 0)
        self.assertEqual(events[0][4], "调用动作流失败：" + middle)

    def test_missing_and_empty_target_flow(self):
        root_flow = make_flow(
            [
                self.make_conditions_step(
                    "missing.macro.json", "call_flow", "continue"
                )
            ]
        )
        events = []
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_matched(1)
        ):
            result = self.run_flow(
                root_flow,
                on_step=lambda *args: events.append(args),
                base_dir=self.tmpdir,
            )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.failed_step, 0)
        self.assertTrue(
            result.error.startswith("第 1 步（多条件等待）调用动作流失败：")
        )
        self.assertIn("missing.macro.json", result.error)
        self.assertEqual([e[2] for e in events], ["ERROR"])
        self.assertTrue(events[0][4].startswith("调用动作流失败："))

        empty_flow = make_flow(
            [self.make_conditions_step("", "call_flow", "continue")]
        )
        events2 = []
        with mock.patch(
            "vision.wait_for_conditions", return_value=self.make_matched(1)
        ):
            result2 = self.run_flow(
                empty_flow, on_step=lambda *args: events2.append(args)
            )
        self.assertEqual(result2.status, "failed")
        self.assertEqual(result2.failed_step, 0)
        self.assertEqual(
            result2.error, "第 1 步（多条件等待）调用动作流失败：未填写动作流路径"
        )
        self.assertEqual(events2[0][2], "ERROR")
        self.assertEqual(events2[0][4], "调用动作流失败：未填写动作流路径")

    def test_child_stop_playback_propagates(self):
        self.write_flow(
            "c.macro.json",
            [
                {"type": "sleep", "ms": 1},
                {"type": "stop_playback"},
                {"type": "sleep", "ms": 1},
            ],
        )
        self.write_flow(
            "b.macro.json",
            [
                self.make_conditions_step("c.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ],
        )
        root_flow = make_flow(
            [
                self.make_conditions_step("b.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ]
        )
        log_file = os.path.join(self.tmpdir, "child_stop.log")
        logger = model.RunLogger(log_file)
        events = []
        try:
            with mock.patch(
                "vision.wait_for_conditions", return_value=self.make_matched(1)
            ):
                result = self.run_flow(
                    root_flow,
                    logger=logger,
                    on_step=lambda *args: events.append(args),
                    base_dir=self.tmpdir,
                )
        finally:
            logger.close()
        with open(log_file, "r", encoding="utf-8") as handle:
            content = handle.read()
        self.assertEqual(result.status, "stopped")
        self.assertEqual(result.executed_loops, 0)
        self.assertEqual(result.total_steps, 2)
        self.assertIsNone(result.error)
        self.assertEqual([e[2] for e in events], ["STOPPED"])
        self.assertEqual(events[0][0], 0)
        self.assertEqual(events[0][4], "子动作流终止回放")
        # C 的终止步骤、B 的调用步骤、A 的调用步骤均记录已终止
        self.assertEqual(content.count("结果=已终止"), 3)
        self.assertIn("子动作流终止回放", content)

    def test_child_abort_propagates(self):
        self.write_flow("b.macro.json", [{"type": "sleep", "ms": 1000}])
        root_flow = make_flow(
            [
                self.make_conditions_step("b.macro.json", "call_flow", "continue"),
                {"type": "sleep", "ms": 1},
            ]
        )
        stop_event = threading.Event()
        timer = threading.Timer(0.1, stop_event.set)
        events = []
        timer.start()
        started = time.monotonic()
        try:
            with mock.patch(
                "vision.wait_for_conditions", return_value=self.make_matched(1)
            ):
                result = self.run_flow(
                    root_flow,
                    stop_event=stop_event,
                    on_step=lambda *args: events.append(args),
                    base_dir=self.tmpdir,
                )
        finally:
            timer.cancel()
        wall_ms = (time.monotonic() - started) * 1000.0
        self.assertEqual(result.status, "aborted")
        self.assertIsNone(result.error)
        self.assertEqual([e[2] for e in events], ["ABORTED"])
        self.assertEqual(events[0][0], 0)
        self.assertEqual(events[0][4], "")
        self.assertLess(wall_ms, 800.0)


if __name__ == "__main__":
    unittest.main()
