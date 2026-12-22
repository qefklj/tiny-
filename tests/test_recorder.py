# -*- coding: utf-8 -*-
"""recorder.py 的测试：A. StepBuilder 纯逻辑；B. Recorder 钩子集成（Wine + Xvfb）。"""
import os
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
import recorder  # noqa: E402
import winapi  # noqa: E402

VK_A = winapi.KEY_NAME_TO_VK["a"]
VK_B = winapi.KEY_NAME_TO_VK["b"]
VK_C = winapi.KEY_NAME_TO_VK["c"]
VK_DOWN = winapi.KEY_NAME_TO_VK["down"]
VK_F9 = winapi.KEY_NAME_TO_VK["f9"]
VK_F10 = winapi.KEY_NAME_TO_VK["f10"]

FIXED_BASELINE = [
    ["#112233", "#112233", "#112233", "#112233", "#112233"],
    ["#112233", "#112233", "#112233", "#112233", "#112233"],
    ["#112233", "#112233", "#112233", "#112233", "#112233"],
    ["#112233", "#112233", "#112233", "#112233", "#112233"],
    ["#112233", "#112233", "#112233", "#112233", "#112233"],
]


def make_config(mouse_path="0", condition_size="40x40", hotkeys=None):
    return {
        "hotkeys": dict(model.DEFAULT_HOTKEYS) if hotkeys is None else dict(hotkeys),
        "record": {"mouse_path": mouse_path, "condition_size": condition_size},
        "ui": {"last_file": ""},
    }


def key_down(vk, t, scan=0, extended=False):
    return {"kind": "key_down", "vk": vk, "scan": scan, "extended": extended, "time": t}


def key_up(vk, t, scan=0, extended=False):
    return {"kind": "key_up", "vk": vk, "scan": scan, "extended": extended, "time": t}


def mouse_down(x, y, t, button="left"):
    return {"kind": "mouse_down", "button": button, "x": x, "y": y, "time": t}


def mouse_up(x, y, t, button="left"):
    return {"kind": "mouse_up", "button": button, "x": x, "y": y, "time": t}


def mouse_move(x, y, t):
    return {"kind": "mouse_move", "x": x, "y": y, "time": t}


def wheel(delta, t, x=0, y=0):
    return {"kind": "wheel", "delta": delta, "x": x, "y": y, "time": t}


def make_builder(**kwargs):
    kwargs.setdefault("screen_size", (1920, 1080))
    return recorder.StepBuilder(**kwargs)


def feed_key_combo(builder, modifier_vks, main_vk, start_time, hold=0.05, step=0.03):
    t = start_time
    for vk in modifier_vks:
        builder.handle_event(key_down(vk, t))
        t += step
    builder.handle_event(key_down(main_vk, t))
    t += hold
    builder.handle_event(key_up(main_vk, t))
    t += step
    for vk in reversed(modifier_vks):
        builder.handle_event(key_up(vk, t))
        t += step
    return t


def press_and_release(builder, x, y, down_time, hold=0.05, button="left", up_x=None, up_y=None):
    builder.handle_event(mouse_down(x, y, down_time, button))
    builder.handle_event(
        mouse_up(
            x if up_x is None else up_x,
            y if up_y is None else up_y,
            down_time + hold,
            button,
        )
    )


class TestConstants(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(recorder.DRAG_THRESHOLD, 5)
        self.assertEqual(recorder.DOUBLE_CLICK_DISTANCE, 4)
        self.assertEqual(recorder.MOUSE_MOVE_STEP_DISTANCE, 10)
        self.assertTrue(issubclass(recorder.RecorderError, RuntimeError))


# ======================= A. StepBuilder 纯逻辑 =======================
class TestClicksAndDelay(unittest.TestCase):
    def test_first_click_has_no_delay(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        steps = builder.get_steps()
        self.assertEqual(steps, [{"type": "click", "x": 100, "y": 100}])
        self.assertNotIn("delay_ms", steps[0])
        self.assertEqual(model.validate_step(steps[0]), [])

    def test_second_click_delay_from_previous_release(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0, hold=0.1)
        press_and_release(builder, 300, 300, 1.5, hold=0.1)
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertNotIn("delay_ms", steps[0])
        self.assertEqual(steps[1]["delay_ms"], 400)
        self.assertEqual(steps[1]["x"], 300)
        self.assertEqual(steps[1]["y"], 300)

    def test_right_and_middle_buttons_write_button_field(self):
        builder = make_builder()
        press_and_release(builder, 10, 20, 1.0, button="right")
        press_and_release(builder, 30, 40, 2.0, button="middle")
        press_and_release(builder, 50, 60, 3.0, button="left")
        steps = builder.get_steps()
        self.assertEqual(len(steps), 3)
        self.assertEqual(steps[0]["button"], "right")
        self.assertEqual(steps[1]["button"], "middle")
        self.assertNotIn("button", steps[2])
        self.assertEqual(steps[1]["delay_ms"], 950)
        for step in steps:
            self.assertEqual(model.validate_step(step), [])

    def test_click_uses_press_point(self):
        builder = make_builder()
        builder.handle_event(mouse_down(100, 100, 1.0))
        builder.handle_event(mouse_up(102, 101, 1.05))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "click")
        self.assertEqual((steps[0]["x"], steps[0]["y"]), (100, 100))

    def test_unmatched_mouse_up_ignored(self):
        builder = make_builder()
        builder.handle_event(mouse_up(10, 10, 1.0))
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(mouse_down(10, 10, 1.1, "left"))
        builder.handle_event(mouse_up(10, 10, 1.2, "right"))
        self.assertEqual(builder.get_steps(), [])


class TestModifierClicks(unittest.TestCase):
    def test_ctrl_click_writes_modifiers(self):
        builder = make_builder()
        builder.handle_event(key_down(winapi.VK_CONTROL, 1.0))
        press_and_release(builder, 100, 100, 1.05)
        builder.handle_event(key_up(winapi.VK_CONTROL, 1.15))
        steps = builder.get_steps()
        self.assertEqual(
            steps, [{"type": "click", "x": 100, "y": 100, "modifiers": "ctrl"}]
        )
        self.assertEqual(model.validate_step(steps[0]), [])

    def test_modifiers_normalized_order(self):
        builder = make_builder()
        builder.handle_event(key_down(winapi.VK_SHIFT, 1.0))
        builder.handle_event(key_down(winapi.VK_CONTROL, 1.02))
        press_and_release(builder, 50, 60, 1.05, button="right")
        builder.handle_event(key_up(winapi.VK_CONTROL, 1.12))
        builder.handle_event(key_up(winapi.VK_SHIFT, 1.14))
        steps = builder.get_steps()
        self.assertEqual(
            steps,
            [
                {
                    "type": "click",
                    "x": 50,
                    "y": 60,
                    "button": "right",
                    "modifiers": "ctrl+shift",
                }
            ],
        )
        self.assertEqual(model.validate_step(steps[0]), [])

    def test_plain_click_has_no_modifiers_field(self):
        builder = make_builder()
        press_and_release(builder, 10, 20, 1.0)
        self.assertNotIn("modifiers", builder.get_steps()[0])

    def test_modifier_released_before_click_not_recorded(self):
        builder = make_builder()
        builder.handle_event(key_down(winapi.VK_CONTROL, 1.0))
        builder.handle_event(key_up(winapi.VK_CONTROL, 1.02))
        press_and_release(builder, 10, 20, 1.05)
        self.assertNotIn("modifiers", builder.get_steps()[0])

    def test_ctrl_double_click_merged(self):
        builder = make_builder()
        builder.handle_event(key_down(winapi.VK_CONTROL, 1.0))
        press_and_release(builder, 100, 100, 1.05, hold=0.02)
        press_and_release(builder, 101, 100, 1.10, hold=0.02)
        builder.handle_event(key_up(winapi.VK_CONTROL, 1.20))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["count"], 2)
        self.assertEqual(steps[0]["modifiers"], "ctrl")
        self.assertEqual(steps[0]["x"], 100)
        self.assertEqual(model.validate_step(steps[0]), [])

    def test_plain_click_then_ctrl_click_not_merged(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.05, hold=0.02)
        builder.handle_event(key_down(winapi.VK_CONTROL, 1.08))
        press_and_release(builder, 100, 100, 1.10, hold=0.02)
        builder.handle_event(key_up(winapi.VK_CONTROL, 1.20))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertNotIn("modifiers", steps[0])
        self.assertEqual(steps[1]["modifiers"], "ctrl")
        self.assertNotIn("count", steps[1])

    def test_ctrl_drag_writes_modifiers(self):
        builder = make_builder()
        builder.handle_event(key_down(winapi.VK_CONTROL, 1.0))
        builder.handle_event(mouse_down(100, 100, 1.05))
        builder.handle_event(mouse_move(130, 140, 1.10))
        builder.handle_event(mouse_up(130, 140, 1.15))
        builder.handle_event(key_up(winapi.VK_CONTROL, 1.20))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "drag")
        self.assertEqual(steps[0]["modifiers"], "ctrl")
        self.assertEqual(steps[0]["x"], 100)
        self.assertEqual(steps[0]["to_x"], 130)
        self.assertEqual(model.validate_step(steps[0]), [])


class TestDoubleClick(unittest.TestCase):
    def test_double_click_merged_within_time(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)          # 抬起 1.05
        press_and_release(builder, 100, 100, 1.30)         # 按下间隔 300ms，抬起 1.35
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "click")
        self.assertEqual(steps[0]["count"], 2)
        self.assertEqual((steps[0]["x"], steps[0]["y"]), (100, 100))
        self.assertNotIn("delay_ms", steps[0])
        self.assertEqual(model.validate_step(steps[0]), [])

    def test_double_click_not_merged_when_slow(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        press_and_release(builder, 100, 100, 1.70)         # 700ms > 双击时间
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertNotIn("count", steps[0])
        self.assertNotIn("count", steps[1])
        self.assertEqual(steps[1]["delay_ms"], 650)

    def test_double_click_not_merged_when_far(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        press_and_release(builder, 110, 100, 1.20)         # 距离 10px > 4px
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        for step in steps:
            self.assertNotIn("count", step)

    def test_third_click_is_new_step(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.00)         # 抬起 1.05
        press_and_release(builder, 100, 100, 1.20)         # 合并，抬起 1.25
        press_and_release(builder, 100, 100, 1.40)         # 第三次，新步骤，抬起 1.45
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["count"], 2)
        self.assertNotIn("count", steps[1])
        self.assertEqual(steps[1]["delay_ms"], 150)
        self.assertNotIn("delay_ms", steps[0])

    def test_double_click_different_button_not_merged(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0, button="left")
        press_and_release(builder, 100, 100, 1.2, button="right")
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[1]["button"], "right")
        self.assertNotIn("count", steps[1])

    def test_other_step_clears_last_click(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        builder.handle_event(key_down(VK_A, 1.1))
        builder.handle_event(key_up(VK_A, 1.15))
        press_and_release(builder, 100, 100, 1.25)
        steps = builder.get_steps()
        self.assertEqual(len(steps), 3)
        self.assertEqual(steps[1]["type"], "key")
        self.assertEqual(steps[2]["type"], "click")
        self.assertNotIn("count", steps[2])


class TestDrag(unittest.TestCase):
    def test_move_at_threshold_creates_drag(self):
        builder = make_builder()
        builder.handle_event(mouse_down(100, 100, 1.0))
        builder.handle_event(mouse_move(105, 100, 1.05))
        builder.handle_event(mouse_up(105, 100, 1.2))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        step = steps[0]
        self.assertEqual(step["type"], "drag")
        self.assertEqual((step["x"], step["y"]), (100, 100))
        self.assertEqual((step["to_x"], step["to_y"]), (105, 100))
        self.assertEqual(step["duration_ms"], 200)
        self.assertNotIn("button", step)
        self.assertNotIn("delay_ms", step)
        self.assertEqual(model.validate_step(step), [])

    def test_small_move_stays_click(self):
        builder = make_builder()
        builder.handle_event(mouse_down(100, 100, 1.0))
        builder.handle_event(mouse_move(102, 101, 1.05))
        builder.handle_event(mouse_up(102, 101, 1.1))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "click")
        self.assertEqual((steps[0]["x"], steps[0]["y"]), (100, 100))

    def test_drag_delay_uses_press_time_and_next_delay_uses_release_time(self):
        builder = make_builder()
        press_and_release(builder, 10, 10, 1.0, hold=0.05)  # 抬起 1.05
        builder.handle_event(mouse_down(20, 20, 1.20))
        builder.handle_event(mouse_move(120, 120, 1.30))
        builder.handle_event(mouse_up(120, 120, 1.45))
        press_and_release(builder, 130, 130, 1.90, hold=0.05)
        steps = builder.get_steps()
        self.assertEqual([step["type"] for step in steps], ["click", "drag", "click"])
        self.assertEqual(steps[1]["delay_ms"], 150)   # 1.20 - 1.05
        self.assertEqual(steps[1]["duration_ms"], 250)  # 1.45 - 1.20
        self.assertEqual(steps[2]["delay_ms"], 450)   # 1.90 - 1.45

    def test_drag_right_button_writes_button(self):
        builder = make_builder()
        builder.handle_event(mouse_down(10, 10, 1.0, button="right"))
        builder.handle_event(mouse_move(40, 40, 1.1))
        builder.handle_event(mouse_up(40, 40, 1.2, button="right"))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "drag")
        self.assertEqual(steps[0]["button"], "right")

    def test_drag_moved_flag_persists_after_returning(self):
        builder = make_builder()
        builder.handle_event(mouse_down(100, 100, 1.0))
        builder.handle_event(mouse_move(110, 100, 1.05))
        builder.handle_event(mouse_move(100, 100, 1.1))
        builder.handle_event(mouse_up(100, 100, 1.2))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["type"], "drag")
        self.assertEqual((steps[0]["to_x"], steps[0]["to_y"]), (100, 100))


class TestMousePath(unittest.TestCase):
    def test_mouse_path_disabled_ignores_moves(self):
        builder = make_builder(mouse_path=False)
        builder.handle_event(mouse_move(100, 100, 1.0))
        builder.handle_event(mouse_move(200, 200, 1.2))
        self.assertEqual(builder.get_steps(), [])

    def test_mouse_path_distance_filter(self):
        builder = make_builder(mouse_path=True)
        builder.handle_event(mouse_move(100, 100, 1.0))     # 首个移动即记录
        builder.handle_event(mouse_move(106, 100, 1.3))     # 6px 不记
        builder.handle_event(mouse_move(112, 100, 1.6))     # 距 100 为 12px，记录
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0], {"type": "mouse_move", "x": 100, "y": 100})
        self.assertEqual(steps[1]["x"], 112)
        self.assertEqual(steps[1]["y"], 100)
        self.assertEqual(steps[1]["delay_ms"], 600)
        for step in steps:
            self.assertEqual(model.validate_step(step), [])

    def test_pressed_moves_do_not_create_mouse_move(self):
        builder = make_builder(mouse_path=True)
        builder.handle_event(mouse_move(50, 50, 0.5))
        builder.handle_event(mouse_down(100, 100, 1.0))
        builder.handle_event(mouse_move(106, 100, 1.05))
        builder.handle_event(mouse_move(120, 120, 1.1))
        builder.handle_event(mouse_move(150, 150, 1.15))
        mid_steps = builder.get_steps()
        self.assertEqual([step["type"] for step in mid_steps], ["mouse_move"])
        builder.handle_event(mouse_up(150, 150, 1.2))
        steps = builder.get_steps()
        self.assertEqual([step["type"] for step in steps], ["mouse_move", "drag"])
        self.assertEqual((steps[1]["to_x"], steps[1]["to_y"]), (150, 150))


class TestWheel(unittest.TestCase):
    def test_wheel_positive_step(self):
        builder = make_builder()
        builder.handle_event(wheel(120, 1.0))
        self.assertEqual(builder.get_steps(), [{"type": "scroll", "dy": 1}])

    def test_wheel_multiple_notches(self):
        builder = make_builder()
        builder.handle_event(wheel(-240, 1.0))
        self.assertEqual(builder.get_steps(), [{"type": "scroll", "dy": -2}])

    def test_wheel_remainder_accumulates(self):
        builder = make_builder()
        builder.handle_event(wheel(60, 1.0))
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(wheel(60, 1.2))
        self.assertEqual(builder.get_steps(), [{"type": "scroll", "dy": 1}])

    def test_wheel_opposite_cancel(self):
        builder = make_builder()
        builder.handle_event(wheel(60, 1.0))
        builder.handle_event(wheel(-60, 1.1))
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(wheel(-60, 1.2))
        builder.handle_event(wheel(60, 1.3))
        self.assertEqual(builder.get_steps(), [])

    def test_wheel_negative_remainder(self):
        builder = make_builder()
        builder.handle_event(wheel(-60, 1.0))
        builder.handle_event(wheel(-60, 1.1))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["dy"], -1)

    def test_wheel_sets_time_base(self):
        builder = make_builder()
        press_and_release(builder, 10, 10, 1.0, hold=0.05)  # 抬起 1.05
        builder.handle_event(wheel(120, 1.30))
        press_and_release(builder, 20, 20, 1.80, hold=0.05)
        steps = builder.get_steps()
        self.assertEqual([step["type"] for step in steps], ["click", "scroll", "click"])
        self.assertEqual(steps[1]["delay_ms"], 250)
        self.assertEqual(steps[2]["delay_ms"], 500)
        for step in steps:
            self.assertEqual(model.validate_step(step), [])


class TestKeyboard(unittest.TestCase):
    def test_ctrl_c(self):
        builder = make_builder()
        feed_key_combo(builder, [winapi.VK_LCONTROL], VK_C, 1.0)
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0], {"type": "key", "keys": "ctrl+c"})
        self.assertEqual(model.validate_step(steps[0]), [])

    def test_modifier_order_normalized(self):
        builder = make_builder()
        feed_key_combo(builder, [winapi.VK_LSHIFT, winapi.VK_CONTROL, winapi.VK_LMENU], VK_C, 1.0)
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["keys"], "ctrl+alt+shift+c")

    def test_auto_repeat_recorded_once(self):
        builder = make_builder()
        builder.handle_event(key_down(VK_A, 1.0))
        builder.handle_event(key_down(VK_A, 1.05))
        builder.handle_event(key_down(VK_A, 1.1))
        builder.handle_event(key_up(VK_A, 1.15))
        builder.handle_event(key_down(VK_A, 1.4))
        builder.handle_event(key_up(VK_A, 1.45))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 2)
        self.assertEqual(steps[0]["keys"], "a")
        self.assertEqual(steps[1]["keys"], "a")
        self.assertEqual(steps[1]["delay_ms"], 400)  # 1.4 - 1.0（上次按下时刻）

    def test_arrow_key_name(self):
        builder = make_builder()
        builder.handle_event(key_down(VK_DOWN, 1.0, scan=0x50, extended=True))
        builder.handle_event(key_up(VK_DOWN, 1.1, scan=0x50, extended=True))
        steps = builder.get_steps()
        self.assertEqual(steps, [{"type": "key", "keys": "down"}])

    def test_modifier_alone_no_step(self):
        builder = make_builder()
        builder.handle_event(key_down(winapi.VK_LCONTROL, 1.0))
        builder.handle_event(key_up(winapi.VK_LCONTROL, 1.1))
        builder.handle_event(key_down(winapi.VK_LSHIFT, 1.2))
        builder.handle_event(key_up(winapi.VK_LSHIFT, 1.3))
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(key_down(VK_A, 1.5))
        builder.handle_event(key_up(VK_A, 1.55))
        steps = builder.get_steps()
        self.assertEqual(steps, [{"type": "key", "keys": "a"}])

    def test_unknown_vk_ignored(self):
        builder = make_builder()
        builder.handle_event(key_down(0xFF, 1.0))
        builder.handle_event(key_up(0xFF, 1.1))
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(key_down(VK_A, 1.5))
        builder.handle_event(key_up(VK_A, 1.55))
        steps = builder.get_steps()
        self.assertEqual(steps, [{"type": "key", "keys": "a"}])
        self.assertNotIn("delay_ms", steps[0])

    def test_key_delay_from_last_step_end_to_press(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0, hold=0.1)  # 抬起 1.1
        feed_key_combo(builder, [winapi.VK_LCONTROL], VK_C, 1.2, hold=0.1)  # c 按下 1.23
        press_and_release(builder, 200, 200, 2.0, hold=0.05)
        steps = builder.get_steps()
        self.assertEqual([step["type"] for step in steps], ["click", "key", "click"])
        # ctrl down 1.20, c down 1.23 -> delay = 1.23 - 1.1 = 130ms
        self.assertEqual(steps[1]["delay_ms"], 130)
        # 下一步 click 按下 2.0，key 步骤结束时刻取按下时刻 1.23 -> 770ms
        self.assertEqual(steps[2]["delay_ms"], 770)

    def test_key_clears_last_click(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        builder.handle_event(key_down(VK_A, 1.1))
        builder.handle_event(key_up(VK_A, 1.15))
        press_and_release(builder, 100, 100, 1.25)
        steps = builder.get_steps()
        self.assertEqual(len(steps), 3)
        self.assertNotIn("count", steps[2])


class TestHotkeySuppression(unittest.TestCase):
    def make_builder_with_hotkeys(self, hotkeys=None):
        config = make_config(hotkeys=hotkeys)
        signatures = recorder.hotkey_signatures_from_config(config)
        self.assertEqual(len(signatures), 3)
        return make_builder(hotkey_signatures=signatures)

    def test_signature_from_combo(self):
        signature = recorder.hotkey_signature_from_combo("Shift+Ctrl+Alt+C")
        self.assertEqual(signature, (frozenset({"ctrl", "alt", "shift"}), VK_C))
        self.assertEqual(
            recorder.hotkey_signature_from_combo("Ctrl+Alt+F9"),
            (frozenset({"ctrl", "alt"}), VK_F9),
        )
        for bad in ("", "ctrl+", "ctrl+a+b", "unknown+c", "ctrl"):
            with self.assertRaises(ValueError):
                recorder.hotkey_signature_from_combo(bad)

    def test_signatures_from_config_ignores_invalid(self):
        config = make_config(hotkeys={
            "record": "Ctrl+Alt+F9",
            "play": "这不是热键",
            "wait_at_cursor": "Shift+Ctrl+Alt+C",
        })
        signatures = recorder.hotkey_signatures_from_config(config)
        self.assertEqual(len(signatures), 2)
        self.assertIn((frozenset({"ctrl", "alt"}), VK_F9), signatures)
        self.assertIn((frozenset({"ctrl", "alt", "shift"}), VK_C), signatures)

    def test_wait_at_cursor_hotkey_produces_no_step(self):
        builder = self.make_builder_with_hotkeys()
        feed_key_combo(builder, [winapi.VK_LSHIFT, winapi.VK_LCONTROL, winapi.VK_LMENU], VK_C, 1.0)
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(key_down(VK_A, 2.0))
        builder.handle_event(key_up(VK_A, 2.05))
        steps = builder.get_steps()
        self.assertEqual(steps, [{"type": "key", "keys": "a"}])
        self.assertNotIn("delay_ms", steps[0])

    def test_record_and_play_hotkeys_suppressed(self):
        builder = self.make_builder_with_hotkeys()
        feed_key_combo(builder, [winapi.VK_LCONTROL, winapi.VK_LMENU], VK_F9, 1.0)
        feed_key_combo(builder, [winapi.VK_CONTROL, winapi.VK_MENU], VK_F10, 1.5)
        self.assertEqual(builder.get_steps(), [])

    def test_hotkey_does_not_touch_time_base(self):
        builder = self.make_builder_with_hotkeys()
        press_and_release(builder, 100, 100, 1.0, hold=0.1)  # 抬起 1.1
        feed_key_combo(builder, [winapi.VK_LCONTROL, winapi.VK_LMENU], VK_F9, 1.5)
        builder.handle_event(key_down(VK_A, 2.0))
        builder.handle_event(key_up(VK_A, 2.05))
        steps = builder.get_steps()
        self.assertEqual([step["type"] for step in steps], ["click", "key"])
        self.assertEqual(steps[1]["keys"], "a")
        self.assertEqual(steps[1]["delay_ms"], 900)  # 2.0 - 1.1

    def test_ordinary_combo_not_suppressed(self):
        builder = self.make_builder_with_hotkeys()
        feed_key_combo(builder, [winapi.VK_LCONTROL], VK_C, 1.0)
        steps = builder.get_steps()
        self.assertEqual(steps, [{"type": "key", "keys": "ctrl+c"}])

    def test_suppress_until_all_keys_released(self):
        builder = self.make_builder_with_hotkeys()
        builder.handle_event(key_down(winapi.VK_LCONTROL, 1.0))
        builder.handle_event(key_down(winapi.VK_LMENU, 1.03))
        builder.handle_event(key_down(VK_F9, 1.06))
        builder.handle_event(key_up(VK_F9, 1.1))
        builder.handle_event(key_down(VK_A, 1.15))  # ctrl+alt 仍按着，处于 suppress
        builder.handle_event(key_up(VK_A, 1.2))
        builder.handle_event(key_up(winapi.VK_LMENU, 1.25))
        builder.handle_event(key_up(winapi.VK_LCONTROL, 1.3))
        self.assertEqual(builder.get_steps(), [])
        builder.handle_event(key_down(VK_B, 1.5))
        builder.handle_event(key_up(VK_B, 1.55))
        self.assertEqual([step["keys"] for step in builder.get_steps()], ["b"])


class TestInsertWaitHere(unittest.TestCase):
    def make_sampler(self, baseline=None):
        calls = []

        def sampler(region):
            calls.append(dict(region))
            return FIXED_BASELINE if baseline is None else baseline

        sampler.calls = calls
        return sampler

    def test_center_region_and_step_fields(self):
        sampler = self.make_sampler()
        builder = make_builder(condition_size=(40, 40), baseline_sampler=sampler)
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(960, 540)):
            step = builder.insert_wait_here()
        self.assertEqual(sampler.calls, [{"x": 940, "y": 520, "w": 40, "h": 40}])
        self.assertEqual(step["type"], "wait_region")
        self.assertEqual(step["region"], {"x": 940, "y": 520, "w": 40, "h": 40})
        self.assertEqual(step["mode"], "match")
        self.assertEqual(step["baseline"], FIXED_BASELINE)
        self.assertEqual(step["tolerance"], 12)
        self.assertEqual(step["min_match_ratio"], 0.9)
        self.assertEqual(step["stable_hits"], 2)
        self.assertEqual(step["poll_ms"], 100)
        self.assertEqual(step["timeout_ms"], 1800000)
        self.assertEqual(step["on_timeout"], "fail")
        self.assertEqual(step["comment"], "鼠标位置条件 (960, 540)")
        self.assertNotIn("delay_ms", step)
        self.assertEqual(model.validate_step(step), [])
        self.assertEqual(builder.get_steps(), [step])

    def test_edge_clamping(self):
        sampler = self.make_sampler()
        builder = make_builder(condition_size=(40, 40), baseline_sampler=sampler)
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(2, 2)):
            step = builder.insert_wait_here()
        self.assertEqual(step["region"], {"x": 0, "y": 0, "w": 40, "h": 40})
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(1918, 1078)):
            step = builder.insert_wait_here()
        self.assertEqual(step["region"], {"x": 1880, "y": 1040, "w": 40, "h": 40})
        self.assertEqual(sampler.calls, [
            {"x": 0, "y": 0, "w": 40, "h": 40},
            {"x": 1880, "y": 1040, "w": 40, "h": 40},
        ])

    def test_custom_condition_size(self):
        sampler = self.make_sampler()
        builder = make_builder(condition_size=(100, 60), baseline_sampler=sampler)
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(960, 540)):
            step = builder.insert_wait_here()
        self.assertEqual(step["region"], {"x": 910, "y": 510, "w": 100, "h": 60})
        self.assertEqual(step["comment"], "鼠标位置条件 (960, 540)")
        self.assertEqual(model.validate_step(step), [])

    def test_condition_size_clamped_to_screen(self):
        sampler = self.make_sampler()
        builder = make_builder(
            condition_size=(40, 40), screen_size=(30, 30), baseline_sampler=sampler
        )
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(10, 10)):
            step = builder.insert_wait_here()
        self.assertEqual(step["region"], {"x": 0, "y": 0, "w": 30, "h": 30})

    def test_insert_resets_time_base_and_clears_click_and_wheel(self):
        sampler = self.make_sampler()
        builder = make_builder(baseline_sampler=sampler)
        press_and_release(builder, 100, 100, 1.0, hold=0.05)   # click，抬起 1.05
        builder.handle_event(wheel(60, 1.10))                  # 余数 60，不成步
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(500, 400)):
            builder.insert_wait_here()
        # 滚轮余数被清空：再来 60 仍不足以成步
        builder.handle_event(wheel(60, 1.20))
        self.assertEqual(len(builder.get_steps()), 2)
        builder.handle_event(wheel(60, 1.25))                  # 到 120，成 scroll
        steps = builder.get_steps()
        self.assertEqual(steps[2], {"type": "scroll", "dy": 1})
        # scroll 前时间基准为 None，scroll 时刻 1.25
        press_and_release(builder, 300, 300, 1.30, hold=0.05)
        steps = builder.get_steps()
        self.assertEqual(steps[3]["type"], "click")
        self.assertEqual(steps[3]["delay_ms"], 50)

    def test_insert_clears_last_click(self):
        sampler = self.make_sampler()
        builder = make_builder(baseline_sampler=sampler)
        press_and_release(builder, 100, 100, 1.0, hold=0.05)
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(960, 540)):
            builder.insert_wait_here()
        press_and_release(builder, 100, 100, 1.20, hold=0.05)  # 与上次点击同位置且在双击时间内
        steps = builder.get_steps()
        self.assertEqual(len(steps), 3)
        self.assertEqual(steps[2]["type"], "click")
        self.assertNotIn("count", steps[2])
        self.assertNotIn("delay_ms", steps[2])

    def test_insert_resets_delay_for_next_click(self):
        sampler = self.make_sampler()
        builder = make_builder(baseline_sampler=sampler)
        press_and_release(builder, 200, 200, 1.0, hold=0.05)
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(960, 540)):
            builder.insert_wait_here()
        press_and_release(builder, 400, 400, 1.20, hold=0.05)
        steps = builder.get_steps()
        self.assertEqual(len(steps), 3)
        self.assertEqual(steps[2]["type"], "click")
        self.assertNotIn("delay_ms", steps[2])

    def test_sampler_error_wrapped_and_steps_unchanged(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0, hold=0.05)
        before = builder.get_steps()

        def bad_sampler(region):
            raise RuntimeError("取色失败")

        builder._baseline_sampler = bad_sampler
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(960, 540)):
            with self.assertRaises(recorder.RecorderError) as ctx:
                builder.insert_wait_here()
        self.assertIn("采样失败", str(ctx.exception))
        self.assertIn("取色失败", str(ctx.exception))
        self.assertEqual(builder.get_steps(), before)
        # 失败不重置时间基准：下一次点击仍按上次抬起时间计算
        press_and_release(builder, 200, 200, 1.30, hold=0.05)
        steps = builder.get_steps()
        self.assertEqual(steps[-1]["delay_ms"], 250)  # 1.30 - 1.05

    def test_insert_returns_deep_copy(self):
        sampler = self.make_sampler()
        builder = make_builder(baseline_sampler=sampler)
        with mock.patch.object(winapi, "get_cursor_pos", return_value=(960, 540)):
            step = builder.insert_wait_here()
        step["region"]["x"] = 0
        step["baseline"][0][0] = "#000000"
        stored = builder.get_steps()[0]
        self.assertEqual(stored["region"]["x"], 940)
        self.assertEqual(stored["baseline"][0][0], "#112233")

    def test_finish_discards_incomplete_press_state(self):
        builder = make_builder()
        builder.handle_event(mouse_down(10, 10, 1.0))
        builder.handle_event(mouse_move(50, 50, 1.05))
        self.assertEqual(builder.finish(), [])
        builder.handle_event(mouse_up(50, 50, 1.2))
        self.assertEqual(builder.get_steps(), [])

        builder.handle_event(key_down(winapi.VK_LCONTROL, 2.0))
        builder.finish()
        builder.handle_event(key_up(winapi.VK_LCONTROL, 2.1))
        builder.handle_event(key_down(VK_A, 2.2))
        builder.handle_event(key_up(VK_A, 2.25))
        steps = builder.get_steps()
        self.assertEqual(len(steps), 1)
        self.assertEqual(steps[0]["keys"], "a")

    def test_finish_returns_deep_copy_and_builder_reusable(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        steps = builder.finish()
        self.assertEqual(len(steps), 1)
        steps[0]["x"] = 999
        self.assertEqual(builder.get_steps()[0]["x"], 100)
        press_and_release(builder, 300, 300, 2.0)
        self.assertEqual(len(builder.get_steps()), 2)

    def test_get_steps_returns_deep_copy(self):
        builder = make_builder()
        press_and_release(builder, 100, 100, 1.0)
        steps = builder.get_steps()
        steps[0]["x"] = 12345
        self.assertEqual(builder.get_steps()[0]["x"], 100)


# ======================= B. Recorder 钩子集成 =======================
def pump_window(root, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update()
        time.sleep(0.01)


class TestRecorderIntegration(unittest.TestCase):
    def setUp(self):
        winapi.set_dpi_aware()
        self._temp_dir = tempfile.TemporaryDirectory()
        config_path = os.path.join(self._temp_dir.name, "macro.ini")
        model.save_config(make_config(), config_path)
        self.config = model.load_config(config_path)

    def tearDown(self):
        self._temp_dir.cleanup()

    def _make_window(self):
        import tkinter as tk

        root = tk.Tk()
        root.title("recorder_probe")
        root.geometry("300x200+500+350")
        root.configure(bg="#2F6FEB")
        root.attributes("-topmost", True)
        root.update()
        time.sleep(0.3)
        root.update()
        return root

    def _move_cursor_to(self, x, y):
        screen = winapi.get_screen_size()
        winapi.send_inputs([winapi.mouse_abs_input(int(x), int(y), winapi.MOUSEEVENTF_MOVE, screen)])
        time.sleep(0.1)
        return winapi.get_cursor_pos()

    def _wait_for_steps(self, rec, count, root=None, timeout=2.0):
        deadline = time.time() + timeout
        steps = []
        while time.time() < deadline:
            steps = rec.get_steps()
            if len(steps) >= count:
                break
            if root is not None:
                root.update()
            time.sleep(0.02)
        return steps

    def test_sendinput_injected_events_are_filtered(self):
        rec = recorder.Recorder(self.config)
        rec.start()
        try:
            time.sleep(0.15)
            screen = winapi.get_screen_size()
            x = max(100, screen[0] // 4)
            y = max(100, screen[1] // 4)
            winapi.send_inputs([winapi.mouse_abs_input(x, y, winapi.MOUSEEVENTF_MOVE, screen)])
            time.sleep(0.03)
            winapi.send_inputs([winapi.mouse_abs_input(x, y, winapi.MOUSEEVENTF_LEFTDOWN, screen)])
            time.sleep(0.02)
            winapi.send_inputs([winapi.mouse_abs_input(x, y, winapi.MOUSEEVENTF_LEFTUP, screen)])
            time.sleep(0.03)
            winapi.send_inputs([winapi.key_input(VK_A), winapi.key_input(VK_A, up=True)])
            time.sleep(0.5)
            self.assertEqual(rec.get_steps(), [])
            self.assertIsNone(rec.last_error)
        finally:
            steps = rec.stop()
        self.assertEqual(steps, [])
        self.assertIsNotNone(rec._thread)
        self.assertFalse(rec._thread.is_alive())
        self.assertEqual(rec.stop(), [])

    def _run_insert_wait_test(self, baseline_sampler=None):
        changes = threading.Event()
        rec = recorder.Recorder(
            self.config, on_change=changes.set, baseline_sampler=baseline_sampler
        )
        root = None
        try:
            root = self._make_window()
            left = root.winfo_rootx()
            top = root.winfo_rooty()
            width = root.winfo_width()
            height = root.winfo_height()
            target_x = left + width // 2
            target_y = top + height // 2
            # 实测 Wine：低级鼠标钩子安装后 SendInput 注入的移动会被消费掉不让光标移动，
            # 所以先移动光标再启动录制；注入事件过滤由 test_sendinput_injected_events_are_filtered 覆盖。
            cursor_x, cursor_y = self._move_cursor_to(target_x, target_y)
            self.assertLessEqual(abs(cursor_x - target_x), 2)
            self.assertLessEqual(abs(cursor_y - target_y), 2)

            rec.start()
            time.sleep(0.15)
            root.update()
            rec.request_insert_wait_at_cursor()
            steps = self._wait_for_steps(rec, 1, root=root)
            self.assertEqual(len(steps), 1)
            step = steps[0]
            self.assertIsNone(rec.last_error)
            self.assertTrue(changes.wait(1.0), "on_change 未被调用")

            region = step["region"]
            self.assertEqual(step["type"], "wait_region")
            self.assertEqual(model.validate_step(step), [])
            self.assertEqual(region["w"], 40)
            self.assertEqual(region["h"], 40)
            # region 以光标为中心（40x40 偶数边长，中心偏移 20）
            self.assertLessEqual(abs(region["x"] + region["w"] // 2 - cursor_x), 1)
            self.assertLessEqual(abs(region["y"] + region["h"] // 2 - cursor_y), 1)
            # region 落在窗口客户区内
            self.assertGreaterEqual(region["x"], left)
            self.assertGreaterEqual(region["y"], top)
            self.assertLessEqual(region["x"] + region["w"], left + width)
            self.assertLessEqual(region["y"] + region["h"], top + height)
            self.assertEqual(step["mode"], "match")
            self.assertEqual(step["comment"], "鼠标位置条件 (%d, %d)" % (cursor_x, cursor_y))
            return step, rec
        except Exception:
            try:
                rec.stop()
            except Exception:
                pass
            raise
        finally:
            if root is not None:
                try:
                    root.destroy()
                except Exception:
                    pass

    def test_insert_wait_at_cursor_with_injected_sampler(self):
        sampled_regions = []
        baseline = [["#2F6FEB"] * 5 for _ in range(5)]

        def sampler(region):
            sampled_regions.append(dict(region))
            return baseline

        step, rec = self._run_insert_wait_test(sampler)
        try:
            self.assertEqual(len(sampled_regions), 1)
            self.assertEqual(sampled_regions[0], step["region"])
            self.assertEqual(step["baseline"], baseline)
            final_steps = rec.stop()
            self.assertEqual(final_steps, [step])
            self.assertFalse(rec._thread.is_alive())
        finally:
            rec.stop()

    def test_insert_wait_at_cursor_real_sampling(self):
        try:
            import vision  # noqa: F401
        except Exception as exc:
            self.skipTest("vision.py 尚未就绪，跳过真实采样验证: %s" % exc)
        step, rec = self._run_insert_wait_test(None)
        try:
            cells = [cell for row in step["baseline"] for cell in row]
            matched = sum(1 for cell in cells if cell.upper() == "#2F6FEB")
            self.assertEqual(cells[12], "#2F6FEB")
            self.assertGreaterEqual(matched, 20)
            final_steps = rec.stop()
            self.assertEqual(len(final_steps), 1)
            self.assertEqual(final_steps[0], step)
            self.assertFalse(rec._thread.is_alive())
        finally:
            rec.stop()

    def test_insert_wait_sampler_failure_sets_last_error(self):
        changes = threading.Event()

        def bad_sampler(region):
            raise ValueError("取色失败")

        rec = recorder.Recorder(
            self.config, on_change=changes.set, baseline_sampler=bad_sampler
        )
        rec.start()
        try:
            time.sleep(0.15)
            rec.request_insert_wait_at_cursor()
            deadline = time.time() + 2.0
            while time.time() < deadline and rec.last_error is None:
                time.sleep(0.02)
            self.assertIn("采样失败", rec.last_error or "")
            self.assertIn("取色失败", rec.last_error or "")
            self.assertTrue(changes.wait(1.0), "on_change 未被调用")
            self.assertEqual(rec.get_steps(), [])
        finally:
            steps = rec.stop()
        self.assertEqual(steps, [])
        self.assertFalse(rec._thread.is_alive())

    def test_request_insert_ignored_before_start(self):
        rec = recorder.Recorder(self.config)
        rec.request_insert_wait_at_cursor()  # 未启动，不应抛异常也不应入队
        self.assertEqual(rec.get_steps(), [])
        self.assertEqual(rec.stop(), [])


if __name__ == "__main__":
    unittest.main()
