# -*- coding: utf-8 -*-
"""vision.py 的单元测试：纯逻辑 + Xvfb 真实窗口集成。"""
import copy
import os
import sys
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
import vision  # noqa: E402
import winapi  # noqa: E402

UNIFORM_BASELINE = [["#2F6FEB"] * 5 for _ in range(5)]
COLORREF_BLUE = 0x00EB6F2F  # #2F6FEB 的 COLORREF


def hex_to_colorref(hex_color):
    red, green, blue = vision.hex_to_rgb(hex_color)
    return red | (green << 8) | (blue << 16)


def make_eval(matches, all_invalid=False, hit_count=None):
    if hit_count is None:
        hit_count = 25 if matches else 0
    hits = [True] * hit_count + [False] * (25 - hit_count)
    return vision.RegionEvaluation(
        hit_count=hit_count,
        total=25,
        ratio=hit_count / 25.0,
        hits=hits,
        matches_baseline=matches,
        invalid_count=25 if all_invalid else 0,
        all_invalid=all_invalid,
    )


def make_wait_step(**overrides):
    step = model.make_wait_region_step(
        {"x": 10, "y": 10, "w": 50, "h": 50},
        copy.deepcopy(UNIFORM_BASELINE),
    )
    step.update(overrides)
    return step


class TestGridAndColorConversions(unittest.TestCase):
    def test_grid_points(self):
        region = {"x": 100, "y": 50, "w": 100, "h": 30}
        points = vision.grid_points(region)
        self.assertEqual(len(points), 25)
        self.assertEqual(points[0], (110, 53))
        self.assertEqual(points[24], (190, 77))
        # 行优先：下标 1 是第 0 行第 1 列，下标 5 是第 1 行第 0 列
        self.assertEqual(points[1], (100 + int(1.5 * 100 / 5), 53))
        self.assertEqual(points[5], (110, 50 + int(1.5 * 30 / 5)))
        self.assertEqual(vision.GRID_COLS, 5)
        self.assertEqual(vision.GRID_ROWS, 5)
        self.assertEqual(vision.TOTAL_POINTS, 25)

    def test_pixel_conversions(self):
        self.assertEqual(vision.pixel_to_rgb(COLORREF_BLUE), (0x2F, 0x6F, 0xEB))
        self.assertEqual(vision.pixel_to_hex(COLORREF_BLUE), "#2F6FEB")
        self.assertEqual(vision.pixel_to_rgb(0x000000), (0, 0, 0))
        self.assertEqual(vision.pixel_to_hex(0x000000), "#000000")
        self.assertEqual(vision.pixel_to_rgb(0x00FFFFFF), (255, 255, 255))
        self.assertEqual(vision.pixel_to_hex(0x00FFFFFF), "#FFFFFF")
        self.assertIsNone(vision.pixel_to_rgb(0xFFFFFFFF))
        self.assertIsNone(vision.pixel_to_hex(0xFFFFFFFF))

    def test_hex_to_rgb(self):
        self.assertEqual(vision.hex_to_rgb("#2F6FEB"), (0x2F, 0x6F, 0xEB))
        self.assertEqual(vision.hex_to_rgb("#2f6feb"), (0x2F, 0x6F, 0xEB))
        self.assertEqual(vision.hex_to_rgb("#000000"), (0, 0, 0))
        self.assertEqual(vision.hex_to_rgb("#ffffff"), (255, 255, 255))
        for bad in ("", "#FFF", "2F6FEB", "#GGGGGG", "#1234567", "red", None, 123):
            with self.assertRaises(ValueError):
                vision.hex_to_rgb(bad)


class TestEvaluateRegion(unittest.TestCase):
    REGION = {"x": 0, "y": 0, "w": 100, "h": 100}

    def evaluate(self, pixels, baseline=None, tolerance=12, min_match_ratio=0.9):
        if baseline is None:
            baseline = UNIFORM_BASELINE
        with mock.patch("winapi.get_pixels", return_value=pixels) as fake:
            result = vision.evaluate_region(
                self.REGION, baseline, tolerance, min_match_ratio
            )
        self.assertEqual(fake.call_count, 1)
        self.assertEqual(fake.call_args[0][0], vision.grid_points(self.REGION))
        return result

    def test_all_hit(self):
        result = self.evaluate([COLORREF_BLUE] * 25)
        self.assertEqual(result.total, 25)
        self.assertEqual(result.hit_count, 25)
        self.assertEqual(result.ratio, 1.0)
        self.assertTrue(result.matches_baseline)
        self.assertTrue(all(result.hits))
        self.assertEqual(len(result.hits), 25)
        self.assertEqual(result.invalid_count, 0)
        self.assertFalse(result.all_invalid)

    def test_partial_hit_and_row_major_order(self):
        pixels = [COLORREF_BLUE] * 25
        pixels[18] = hex_to_colorref("#000000")  # 第 3 行第 3 列
        pixels[24] = hex_to_colorref("#FFFFFF")
        result = self.evaluate(pixels, tolerance=12, min_match_ratio=0.95)
        self.assertEqual(result.hit_count, 23)
        self.assertAlmostEqual(result.ratio, 23 / 25.0)
        self.assertFalse(result.matches_baseline)
        self.assertTrue(result.hits[18] is False)
        self.assertFalse(result.hits[24])
        self.assertTrue(result.hits[17])
        self.assertEqual(result.invalid_count, 0)

    def test_tolerance_boundary(self):
        baseline = [["#808080"] * 5 for _ in range(5)]
        pixels = [0x00808080] * 25
        pixels[0] = hex_to_colorref("#8A8080")  # R +10，等于 tolerance 算命中
        pixels[1] = hex_to_colorref("#80808B")  # B +11，超过 tolerance 不命中
        pixels[2] = hex_to_colorref("#768080")  # R -10，绝对值等于 tolerance 算命中
        result = self.evaluate(pixels, baseline=baseline, tolerance=10)
        self.assertTrue(result.hits[0])
        self.assertFalse(result.hits[1])
        self.assertTrue(result.hits[2])
        self.assertEqual(result.hit_count, 24)

    def test_invalid_pixels_count_as_miss(self):
        pixels = [COLORREF_BLUE] * 25
        pixels[5] = 0xFFFFFFFF
        pixels[12] = 0xFFFFFFFF
        result = self.evaluate(pixels)
        self.assertEqual(result.hit_count, 23)
        self.assertEqual(result.invalid_count, 2)
        self.assertFalse(result.all_invalid)
        self.assertFalse(result.hits[5])
        self.assertFalse(result.hits[12])
        self.assertTrue(result.matches_baseline)  # 23/25 = 0.92 >= 0.9

    def test_all_invalid(self):
        result = self.evaluate([0xFFFFFFFF] * 25)
        self.assertEqual(result.hit_count, 0)
        self.assertEqual(result.ratio, 0.0)
        self.assertEqual(result.invalid_count, 25)
        self.assertTrue(result.all_invalid)
        self.assertFalse(result.matches_baseline)
        self.assertEqual(result.hits, [False] * 25)

    def test_ratio_equal_to_min_match_ratio(self):
        baseline = [["#FFFFFF"] * 5 for _ in range(5)]
        white = 0x00FFFFFF
        black = 0x000000
        at_boundary = self.evaluate(
            [white] * 15 + [black] * 10,
            baseline=baseline,
            tolerance=12,
            min_match_ratio=0.6,
        )
        self.assertEqual(at_boundary.hit_count, 15)
        self.assertTrue(at_boundary.matches_baseline)

        below_boundary = self.evaluate(
            [white] * 14 + [black] * 11,
            baseline=baseline,
            tolerance=12,
            min_match_ratio=0.6,
        )
        self.assertEqual(below_boundary.hit_count, 14)
        self.assertFalse(below_boundary.matches_baseline)


class TestConditionSatisfied(unittest.TestCase):
    def test_match_mode(self):
        self.assertTrue(vision.condition_satisfied(make_eval(True), "match"))
        self.assertFalse(vision.condition_satisfied(make_eval(False), "match"))

    def test_not_match_mode(self):
        self.assertTrue(vision.condition_satisfied(make_eval(False), "not_match"))
        self.assertFalse(vision.condition_satisfied(make_eval(True), "not_match"))
        # 全部取色失败时不能判定为"不再匹配"
        all_invalid = make_eval(False, all_invalid=True)
        self.assertFalse(vision.condition_satisfied(all_invalid, "not_match"))

    def test_invalid_mode_raises(self):
        for bad in ("other", "", None, "MATCH"):
            with self.assertRaises(ValueError):
                vision.condition_satisfied(make_eval(True), bad)


class TestSampleBaseline(unittest.TestCase):
    REGION = {"x": 10, "y": 20, "w": 50, "h": 50}

    def test_sample_returns_uppercase_hex_grid(self):
        with mock.patch("winapi.get_pixels", return_value=[COLORREF_BLUE] * 25) as fake:
            baseline = vision.sample_baseline(self.REGION)
        self.assertEqual(len(baseline), 5)
        for row in baseline:
            self.assertEqual(len(row), 5)
            self.assertEqual(row, ["#2F6FEB"] * 5)
        self.assertEqual(fake.call_args[0][0], vision.grid_points(self.REGION))

    def test_sample_invalid_point_raises_with_coordinate(self):
        pixels = [COLORREF_BLUE] * 25
        pixels[12] = 0xFFFFFFFF  # row=2, col=2 -> (10+25, 20+25) = (35, 45)
        with mock.patch("winapi.get_pixels", return_value=pixels):
            with self.assertRaises(vision.VisionError) as ctx:
                vision.sample_baseline(self.REGION)
        message = str(ctx.exception)
        self.assertIn("(35, 45)", message)
        self.assertIn("取色无效", message)

    def test_sample_too_small_region_raises(self):
        for region in (
            {"x": 0, "y": 0, "w": 4, "h": 40},
            {"x": 0, "y": 0, "w": 40, "h": 4},
        ):
            with mock.patch("winapi.get_pixels", return_value=[COLORREF_BLUE] * 25) as fake:
                with self.assertRaises(vision.VisionError):
                    vision.sample_baseline(region)
            self.assertEqual(fake.call_count, 0)

    def test_sample_pixels_short_raises(self):
        with mock.patch("winapi.get_pixels", return_value=[COLORREF_BLUE] * 5):
            with self.assertRaises(vision.VisionError):
                vision.sample_baseline(self.REGION)


class TestWaitForRegion(unittest.TestCase):
    def test_stable_hits_requires_consecutive_and_resets(self):
        events = [make_eval(True), make_eval(False), make_eval(True), make_eval(True)]
        polls = []
        step = make_wait_step(stable_hits=2, poll_ms=10, timeout_ms=1000)
        with mock.patch("vision.evaluate_region", side_effect=events) as fake:
            outcome = vision.wait_for_region(
                step,
                threading.Event(),
                on_poll=lambda ev, elapsed, attempt: polls.append((ev, elapsed, attempt)),
            )
        self.assertEqual(outcome.status, "matched")
        self.assertEqual(outcome.attempts, 4)
        self.assertIs(outcome.last_eval, events[3])
        self.assertEqual(fake.call_count, 4)
        self.assertEqual(len(polls), 4)
        self.assertEqual([item[2] for item in polls], [1, 2, 3, 4])
        for index, item in enumerate(polls):
            self.assertIs(item[0], events[index])
            self.assertGreaterEqual(item[1], 0.0)
        first_call = fake.call_args_list[0]
        self.assertEqual(first_call[0][0], step["region"])
        self.assertEqual(first_call[0][1], step["baseline"])
        self.assertEqual(first_call[0][2], step["tolerance"])
        self.assertEqual(first_call[0][3], step["min_match_ratio"])

    def test_timeout_status_and_elapsed_lower_bound(self):
        step = make_wait_step(stable_hits=2, poll_ms=10, timeout_ms=60)
        never = make_eval(False)
        polls = []
        started = time.monotonic()
        with mock.patch("vision.evaluate_region", return_value=never):
            outcome = vision.wait_for_region(
                step,
                threading.Event(),
                on_poll=lambda ev, elapsed, attempt: polls.append(attempt),
            )
        wall_ms = (time.monotonic() - started) * 1000.0
        self.assertEqual(outcome.status, "timeout")
        self.assertGreaterEqual(outcome.elapsed_ms, 60.0)
        self.assertGreaterEqual(wall_ms, 50.0)
        self.assertLess(wall_ms, 1000.0)
        self.assertIs(outcome.last_eval, never)
        self.assertGreaterEqual(outcome.attempts, 2)
        self.assertEqual(len(polls), outcome.attempts)
        self.assertEqual(polls, list(range(1, outcome.attempts + 1)))

    def test_timeout_smaller_than_poll_does_not_sleep_full_poll(self):
        step = make_wait_step(stable_hits=2, poll_ms=500, timeout_ms=10)
        never = make_eval(False)
        polls = []
        started = time.monotonic()
        with mock.patch("vision.evaluate_region", return_value=never):
            outcome = vision.wait_for_region(
                step,
                threading.Event(),
                on_poll=lambda ev, elapsed, attempt: polls.append(attempt),
            )
        wall_ms = (time.monotonic() - started) * 1000.0
        self.assertEqual(outcome.status, "timeout")
        self.assertGreaterEqual(outcome.elapsed_ms, 10.0)
        # 若睡满 poll_ms=500 会远超此上限
        self.assertLess(wall_ms, 300.0)
        self.assertGreaterEqual(outcome.attempts, 1)
        self.assertEqual(len(polls), outcome.attempts)

    def test_stop_event_preset_aborts_immediately(self):
        stop_event = threading.Event()
        stop_event.set()
        polls = []
        step = make_wait_step(poll_ms=100, timeout_ms=5000)
        with mock.patch("vision.evaluate_region") as fake:
            outcome = vision.wait_for_region(
                step,
                stop_event,
                on_poll=lambda ev, elapsed, attempt: polls.append(attempt),
            )
        self.assertEqual(outcome.status, "aborted")
        self.assertEqual(outcome.attempts, 0)
        self.assertIsNone(outcome.last_eval)
        self.assertEqual(fake.call_count, 0)
        self.assertEqual(polls, [])
        self.assertLess(outcome.elapsed_ms, 100.0)

    def test_abort_during_wait_wakes_promptly(self):
        stop_event = threading.Event()
        never = make_eval(False)
        polls = []
        step = make_wait_step(stable_hits=1, poll_ms=1000, timeout_ms=5000)
        timer = threading.Timer(0.08, stop_event.set)
        started = time.monotonic()
        timer.start()
        try:
            with mock.patch("vision.evaluate_region", return_value=never):
                outcome = vision.wait_for_region(
                    step,
                    stop_event,
                    on_poll=lambda ev, elapsed, attempt: polls.append(attempt),
                )
        finally:
            timer.cancel()
        wall_ms = (time.monotonic() - started) * 1000.0
        self.assertEqual(outcome.status, "aborted")
        self.assertEqual(outcome.attempts, 1)
        self.assertIs(outcome.last_eval, never)
        self.assertEqual(len(polls), outcome.attempts)
        # poll_ms=1000/timeout_ms=5000，若未及时唤醒会远超此上限
        self.assertLess(wall_ms, 600.0)
        self.assertGreaterEqual(outcome.elapsed_ms, 60.0)


def make_conditions_step(**overrides):
    first = model.make_wait_condition(
        {"x": 10, "y": 10, "w": 50, "h": 50},
        copy.deepcopy(UNIFORM_BASELINE),
        "match",
    )
    second = model.make_wait_condition(
        {"x": 100, "y": 100, "w": 40, "h": 40},
        copy.deepcopy(UNIFORM_BASELINE),
        "not_match",
    )
    step = model.make_wait_conditions_step([first, second])
    step.update(overrides)
    return step


class TestWaitForConditions(unittest.TestCase):
    def test_empty_conditions_raises(self):
        for conditions in (None, [], "bad"):
            step = {"type": "wait_conditions"}
            if conditions is not None:
                step["conditions"] = conditions
            with self.assertRaises(ValueError):
                vision.wait_for_conditions(step, threading.Event())

    def test_all_conditions_must_satisfy_with_independent_streaks(self):
        # 条件1 match stable=2；条件2 not_match stable=2（不匹配才算满足）
        step = make_conditions_step(poll_ms=10, timeout_ms=1000)
        step["conditions"][0]["stable_hits"] = 2
        step["conditions"][1]["stable_hits"] = 2
        c1 = [make_eval(True), make_eval(False), make_eval(True), make_eval(True)]
        c2 = [make_eval(True), make_eval(False), make_eval(False), make_eval(False)]
        events = []
        for a, b in zip(c1, c2):
            events.extend([a, b])
        polls = []
        with mock.patch("vision.evaluate_region", side_effect=events) as fake:
            outcome = vision.wait_for_conditions(
                step,
                threading.Event(),
                on_poll=lambda evals, elapsed, attempt: polls.append((evals, attempt)),
            )
        self.assertEqual(outcome.status, "matched")
        self.assertEqual(outcome.attempts, 4)
        self.assertEqual(len(outcome.last_evals), 2)
        self.assertIs(outcome.last_evals[0], c1[3])
        self.assertIs(outcome.last_evals[1], c2[3])
        self.assertEqual(fake.call_count, 8)
        self.assertEqual([item[1] for item in polls], [1, 2, 3, 4])
        self.assertEqual([len(item[0]) for item in polls], [2, 2, 2, 2])
        # 每个条件独立使用自己的容差与最低匹配比例
        calls = fake.call_args_list
        self.assertEqual(calls[0][0][0], step["conditions"][0]["region"])
        self.assertEqual(calls[0][0][2], step["conditions"][0]["tolerance"])
        self.assertEqual(calls[0][0][3], step["conditions"][0]["min_match_ratio"])
        self.assertEqual(calls[1][0][0], step["conditions"][1]["region"])
        self.assertEqual(calls[1][0][2], step["conditions"][1]["tolerance"])
        self.assertEqual(calls[1][0][3], step["conditions"][1]["min_match_ratio"])

    def test_timeout_and_last_evals(self):
        step = make_conditions_step(poll_ms=10, timeout_ms=50)
        step["conditions"][0]["stable_hits"] = 100
        evals = [make_eval(True), make_eval(False)]
        started = time.monotonic()
        with mock.patch("vision.evaluate_region", side_effect=evals * 200):
            outcome = vision.wait_for_conditions(step, threading.Event())
        wall_ms = (time.monotonic() - started) * 1000.0
        self.assertEqual(outcome.status, "timeout")
        self.assertGreaterEqual(outcome.elapsed_ms, 50.0)
        # Wine/Xvfb 全量套件下偶发数秒级调度停顿，这里只做“没有卡死”的宽松上限
        self.assertLess(wall_ms, 6000.0)
        self.assertGreaterEqual(outcome.attempts, 2)
        self.assertEqual(len(outcome.last_evals), 2)
        self.assertIsNotNone(outcome.last_evals[0])
        self.assertIsNotNone(outcome.last_evals[1])

    def test_aborted_preset_returns_without_polling(self):
        stop_event = threading.Event()
        stop_event.set()
        step = make_conditions_step(poll_ms=100, timeout_ms=5000)
        with mock.patch("vision.evaluate_region") as fake:
            outcome = vision.wait_for_conditions(step, stop_event)
        self.assertEqual(outcome.status, "aborted")
        self.assertEqual(outcome.attempts, 0)
        self.assertEqual(outcome.last_evals, [None, None])
        self.assertEqual(fake.call_count, 0)

    def test_abort_during_wait_wakes_promptly(self):
        stop_event = threading.Event()
        step = make_conditions_step(poll_ms=1000, timeout_ms=5000)
        step["conditions"][0]["stable_hits"] = 1
        step["conditions"][1]["stable_hits"] = 1
        evals = [make_eval(True), make_eval(True)]  # 条件2为not_match，不满足
        timer = threading.Timer(0.08, stop_event.set)
        started = time.monotonic()
        timer.start()
        try:
            with mock.patch("vision.evaluate_region", side_effect=evals * 10):
                outcome = vision.wait_for_conditions(step, stop_event)
        finally:
            timer.cancel()
        wall_ms = (time.monotonic() - started) * 1000.0
        self.assertEqual(outcome.status, "aborted")
        self.assertEqual(outcome.attempts, 1)
        self.assertLess(wall_ms, 600.0)


class TestVisionRealScreen(unittest.TestCase):
    """在 Xvfb 真实 X11/Wine 屏幕上验证取色与等待区域。"""

    @classmethod
    def setUpClass(cls):
        winapi.set_dpi_aware()

    def _make_window(self):
        import tkinter as tk

        root = tk.Tk()
        root.title("vision_screen_test")
        root.attributes("-topmost", True)
        root.geometry("300x200+150+150")
        root.configure(bg="#2F6FEB")
        root.update()
        time.sleep(0.4)
        root.update()
        left = root.winfo_rootx()
        top = root.winfo_rooty()
        width = root.winfo_width()
        height = root.winfo_height()
        region = {
            "x": left + (width - 60) // 2,
            "y": top + (height - 40) // 2,
            "w": 60,
            "h": 40,
        }
        return root, region

    def test_sample_and_evaluate_real_window(self):
        root, region = self._make_window()
        try:
            baseline = vision.sample_baseline(region)
            self.assertEqual(len(baseline), 5)
            for row in baseline:
                self.assertEqual(len(row), 5)
                self.assertEqual(row, ["#2F6FEB"] * 5)

            root.configure(bg="#FF0000")
            root.update()
            time.sleep(0.4)
            root.update()
            evaluation = vision.evaluate_region(region, baseline, 12, 0.9)
            self.assertEqual(evaluation.hit_count, 0)
            self.assertFalse(evaluation.matches_baseline)
            self.assertEqual(evaluation.invalid_count, 0)
            self.assertFalse(evaluation.all_invalid)
        finally:
            root.destroy()

    def test_wait_for_region_real_window_matches_after_color_change(self):
        root, region = self._make_window()
        try:
            baseline = vision.sample_baseline(region)
            # 先改成错误颜色（红），150ms 后再切成基准颜色（蓝）
            root.configure(bg="#FF0000")
            root.update()
            time.sleep(0.4)
            root.update()

            step = model.make_wait_region_step(region, baseline, mode="match")
            step["stable_hits"] = 2
            step["poll_ms"] = 10
            step["timeout_ms"] = 800
            stop_event = threading.Event()
            result_box = {}

            def worker():
                try:
                    result_box["outcome"] = vision.wait_for_region(step, stop_event)
                except BaseException as exc:  # pragma: no cover - 失败时带回主线程
                    result_box["error"] = exc
                finally:
                    result_box["done"] = True

            root.after(150, lambda: root.configure(bg="#2F6FEB"))
            thread = threading.Thread(target=worker)
            thread.daemon = True
            thread.start()
            deadline = time.time() + 3.0
            while not result_box.get("done") and time.time() < deadline:
                root.update()
                time.sleep(0.01)
            root.update()
            thread.join(1.5)
            if "error" in result_box:
                raise result_box["error"]
            self.assertIn("done", result_box, "wait_for_region 未在 3 秒内返回")
            outcome = result_box["outcome"]
            self.assertEqual(outcome.status, "matched")
            self.assertLess(outcome.elapsed_ms, 1000.0)
            self.assertGreaterEqual(outcome.attempts, 2)
            self.assertIsNotNone(outcome.last_eval)
            self.assertTrue(outcome.last_eval.matches_baseline)
            self.assertGreaterEqual(outcome.last_eval.hit_count, 23)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
