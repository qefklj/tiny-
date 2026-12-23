# -*- coding: utf-8 -*-
"""model.py 的纯逻辑单元测试（不依赖屏幕）。"""
import copy
import datetime
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from unittest import mock

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import model  # noqa: E402


VALID_BASELINE = [
    ["#2F6FEB", "#2F6FEB", "#FFFFFF", "#2F6FEB", "#2F6FEB"],
    ["#2F6FEB", "#FFFFFF", "#FFFFFF", "#FFFFFF", "#2F6FEB"],
    ["#2F6FEB", "#2F6FEB", "#FFFFFF", "#2F6FEB", "#2F6FEB"],
    ["#2F6FEB", "#FFFFFF", "#2F6FEB", "#FFFFFF", "#2F6FEB"],
    ["#2F6FEB", "#2F6FEB", "#2F6FEB", "#2F6FEB", "#2F6FEB"],
]

SAMPLE_FLOW = {
    "format": "macro-flow",
    "version": 1,
    "meta": {
        "name": "查询后复制到表单",
        "created": "2026-12-21T16:50:00+08:00",
        "screen": {"width": 1920, "height": 1080},
    },
    "settings": {"speed": 1.0, "loops": 1, "loop_interval_ms": 0},
    "steps": [
        {"type": "click", "x": 860, "y": 180, "comment": "点击查询"},
        {
            "type": "wait_region",
            "comment": "等结果表格的表头出现",
            "region": {"x": 420, "y": 260, "w": 100, "h": 30},
            "mode": "match",
            "baseline": VALID_BASELINE,
            "tolerance": 12,
            "min_match_ratio": 0.9,
            "stable_hits": 2,
            "poll_ms": 100,
            "timeout_ms": 30000,
            "on_timeout": "fail",
        },
        {"type": "click", "x": 450, "y": 340, "comment": "点击第一行单元格"},
        {"type": "key", "keys": "ctrl+c", "delay_ms": 150},
        {"type": "click", "x": 1200, "y": 420, "comment": "点击表单输入框"},
        {"type": "key", "keys": "ctrl+v", "delay_ms": 150},
        {"type": "click", "x": 1300, "y": 600, "comment": "点击提交"},
    ],
}


def make_valid_wait_step():
    region = {"x": 10, "y": 20, "w": 40, "h": 40}
    return model.make_wait_region_step(region, copy.deepcopy(VALID_BASELINE))


def make_valid_condition(x=10, y=20, mode="match"):
    return model.make_wait_condition(
        {"x": x, "y": y, "w": 40, "h": 40},
        copy.deepcopy(VALID_BASELINE),
        mode,
    )


def make_valid_wait_conditions_step():
    return model.make_wait_conditions_step(
        [make_valid_condition(10, 20, "match"), make_valid_condition(60, 70, "not_match")],
        "continue",
        "",
    )


class TestConstants(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(model.FORMAT_NAME, "macro-flow")
        self.assertEqual(model.FORMAT_VERSION, 1)
        self.assertEqual(
            model.STEP_TYPES,
            (
                "mouse_move",
                "click",
                "drag",
                "scroll",
                "key",
                "text",
                "sleep",
                "wait_region",
                "wait_conditions",
                "stop_playback",
            ),
        )
        self.assertEqual(model.MAX_CONDITIONS, 20)
        self.assertEqual(model.ON_MATCH_VALUES, ("continue", "call_flow"))
        self.assertEqual(
            model.DEFAULT_SETTINGS,
            {"speed": 1.0, "loops": 1, "loop_interval_ms": 0},
        )
        self.assertEqual(
            model.WAIT_DEFAULTS,
            {
                "mode": "match",
                "tolerance": 12,
                "min_match_ratio": 0.9,
                "stable_hits": 2,
                "poll_ms": 100,
                "timeout_ms": 1800000,
                "on_timeout": "fail",
            },
        )
        self.assertEqual(
            model.DEFAULT_HOTKEYS,
            {
                "record": "Ctrl+Alt+F9",
                "play": "Ctrl+Alt+F10",
                "wait_at_cursor": "Shift+Ctrl+Alt+C",
            },
        )
        self.assertEqual(model.DEFAULT_CONDITION_SIZE, (40, 40))
        self.assertEqual(model.UI_THEMES, ("light", "dark"))
        self.assertEqual(model.FONT_SCALES, ("1.0", "1.25", "1.5"))


class TestFlowBuilding(unittest.TestCase):
    def test_new_flow(self):
        flow = model.new_flow("我的流程", (1920, 1080))
        self.assertEqual(flow["format"], "macro-flow")
        self.assertEqual(flow["version"], 1)
        self.assertEqual(flow["meta"]["name"], "我的流程")
        self.assertEqual(flow["meta"]["screen"], {"width": 1920, "height": 1080})
        self.assertEqual(flow["settings"], model.DEFAULT_SETTINGS)
        self.assertIsNot(flow["settings"], model.DEFAULT_SETTINGS)
        self.assertEqual(flow["steps"], [])
        created = flow["meta"]["created"]
        parsed = datetime.datetime.fromisoformat(created)
        self.assertIsNotNone(parsed.tzinfo)
        # 修改返回对象不应污染默认常量
        flow["settings"]["speed"] = 2.0
        self.assertEqual(model.DEFAULT_SETTINGS["speed"], 1.0)

    def test_default_step_all_types(self):
        self.assertEqual(model.default_step("mouse_move"), {"type": "mouse_move", "x": 0, "y": 0})
        self.assertEqual(
            model.default_step("click"),
            {"type": "click", "x": 0, "y": 0, "button": "left", "count": 1},
        )
        self.assertEqual(
            model.default_step("drag"),
            {
                "type": "drag",
                "x": 0,
                "y": 0,
                "to_x": 0,
                "to_y": 0,
                "button": "left",
                "duration_ms": 300,
            },
        )
        self.assertEqual(model.default_step("scroll"), {"type": "scroll", "dy": 1})
        self.assertEqual(
            model.default_step("key"),
            {"type": "key", "keys": "enter", "action": "press"},
        )
        self.assertEqual(model.default_step("text"), {"type": "text", "text": "文本"})
        self.assertEqual(model.default_step("sleep"), {"type": "sleep", "ms": 100})
        wait_step = model.default_step("wait_region")
        self.assertEqual(
            wait_step,
            {
                "type": "wait_region",
                "region": {"x": 0, "y": 0, "w": 40, "h": 40},
                "mode": "match",
                "baseline": None,
                "tolerance": 12,
                "min_match_ratio": 0.9,
                "stable_hits": 2,
                "poll_ms": 100,
                "timeout_ms": 1800000,
                "on_timeout": "fail",
            },
        )
        self.assertEqual(
            model.default_step("wait_conditions"),
            {
                "type": "wait_conditions",
                "conditions": [],
                "poll_ms": 100,
                "timeout_ms": 1800000,
                "on_timeout": "fail",
                "on_match": "continue",
                "target_flow": "",
            },
        )
        self.assertEqual(model.default_step("stop_playback"), {"type": "stop_playback"})
        # 每次返回新对象
        self.assertIsNot(model.default_step("wait_region")["region"], model.default_step("wait_region")["region"])
        self.assertIsNot(
            model.default_step("wait_conditions")["conditions"],
            model.default_step("wait_conditions")["conditions"],
        )
        with self.assertRaises(ValueError):
            model.default_step("unknown")

    def test_make_wait_region_step(self):
        region = {"x": 10, "y": 20, "w": 40, "h": 40}
        baseline = copy.deepcopy(VALID_BASELINE)
        step = model.make_wait_region_step(region, baseline, mode="not_match", comment="测试")
        self.assertEqual(step["type"], "wait_region")
        self.assertEqual(step["region"], region)
        self.assertEqual(step["mode"], "not_match")
        self.assertEqual(step["baseline"], baseline)
        self.assertEqual(step["comment"], "测试")
        for key in ("tolerance", "min_match_ratio", "stable_hits", "poll_ms", "timeout_ms", "on_timeout"):
            self.assertEqual(step[key], model.WAIT_DEFAULTS[key])
        self.assertEqual(model.validate_step(step), [])
        # 深拷贝：修改原输入不影响步骤
        region["w"] = 500
        baseline[0][0] = "#000000"
        self.assertEqual(step["region"]["w"], 40)
        self.assertEqual(step["baseline"][0][0], "#2F6FEB")
        # 空注释不写入 comment
        step2 = model.make_wait_region_step({"x": 0, "y": 0, "w": 40, "h": 40}, VALID_BASELINE, comment="")
        self.assertNotIn("comment", step2)
        self.assertEqual(step2["mode"], "match")

    def test_make_wait_condition_and_step(self):
        region = {"x": 10, "y": 20, "w": 40, "h": 40}
        baseline = copy.deepcopy(VALID_BASELINE)
        condition = model.make_wait_condition(region, baseline, "not_match")
        self.assertEqual(
            condition,
            {
                "region": {"x": 10, "y": 20, "w": 40, "h": 40},
                "baseline": baseline,
                "mode": "not_match",
                "tolerance": 12,
                "min_match_ratio": 0.9,
                "stable_hits": 2,
            },
        )
        # 深拷贝：修改原输入不影响条件
        region["w"] = 500
        baseline[0][0] = "#000000"
        self.assertEqual(condition["region"]["w"], 40)
        self.assertEqual(condition["baseline"][0][0], "#2F6FEB")

        raw_condition = make_valid_condition(1, 2)
        raw_condition.pop("tolerance")
        step = model.make_wait_conditions_step(
            [raw_condition], on_match="call_flow", target_flow="b.macro.json", comment="跳转"
        )
        self.assertEqual(step["type"], "wait_conditions")
        self.assertEqual(step["on_match"], "call_flow")
        self.assertEqual(step["target_flow"], "b.macro.json")
        self.assertEqual(step["comment"], "跳转")
        self.assertEqual(step["poll_ms"], model.WAIT_DEFAULTS["poll_ms"])
        self.assertEqual(step["timeout_ms"], model.WAIT_DEFAULTS["timeout_ms"])
        self.assertEqual(step["on_timeout"], model.WAIT_DEFAULTS["on_timeout"])
        self.assertEqual(step["conditions"][0]["tolerance"], model.WAIT_DEFAULTS["tolerance"])
        self.assertEqual(step["conditions"][0]["min_match_ratio"], model.WAIT_DEFAULTS["min_match_ratio"])
        self.assertEqual(step["conditions"][0]["stable_hits"], model.WAIT_DEFAULTS["stable_hits"])
        self.assertNotIn("comment", model.make_wait_conditions_step([make_valid_condition()], comment=""))
        self.assertEqual(model.validate_step(step), [])

    def test_sample_flow_is_valid(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        self.assertEqual(model.validate_flow(flow), [])


class TestValidation(unittest.TestCase):
    def assert_top_error(self, data, keyword):
        errors = model.validate_flow(data)
        self.assertTrue(errors, "应当有校验错误：%r" % (data,))
        for error in errors:
            self.assertFalse(error.startswith("第 "), "顶层错误不应带步骤前缀：%s" % error)
        self.assertTrue(
            any(keyword in error for error in errors),
            "错误信息 %r 未包含 %r" % (errors, keyword),
        )
        return errors

    def assert_step_error(self, step, keyword, index=0):
        errors = model.validate_step(step, index)
        self.assertTrue(errors, "应当有校验错误：%r" % (step,))
        prefix = "第 %d 步" % (index + 1)
        for error in errors:
            self.assertTrue(
                error.startswith(prefix),
                "错误信息 %r 应以 %r 开头" % (error, prefix),
            )
        self.assertTrue(
            any(keyword in error for error in errors),
            "错误信息 %r 未包含 %r" % (errors, keyword),
        )
        return errors

    def test_top_level_errors(self):
        for bad in ([], "text", 123, None):
            errors = model.validate_flow(bad)
            self.assertTrue(errors)
            for error in errors:
                self.assertFalse(error.startswith("第 "))
        self.assertIn("动作流顶层必须是对象", model.validate_flow("text"))

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["format"] = "other"
        self.assert_top_error(flow, "格式标识")

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["version"] = 2
        errors = self.assert_top_error(flow, "版本号")
        self.assertTrue(any("2" in error for error in errors))

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["version"] = True
        self.assert_top_error(flow, "版本号")

    def test_meta_errors(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["meta"] = "bad"
        self.assert_top_error(flow, "基本信息")

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["meta"]["screen"] = {"width": 0, "height": -1}
        errors = self.assert_top_error(flow, "屏幕宽度")
        self.assertTrue(any("屏幕高度" in error for error in errors))

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["meta"]["screen"] = "bad"
        self.assert_top_error(flow, "屏幕信息")

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["meta"]["name"] = 123
        self.assert_top_error(flow, "名称")

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["meta"]["created"] = 123
        self.assert_top_error(flow, "创建时间")

        flow = copy.deepcopy(SAMPLE_FLOW)
        del flow["meta"]
        self.assertEqual(model.validate_flow(flow), [])

    def test_settings_errors(self):
        for bad_speed in (0, 11, "x", True, None):
            flow = copy.deepcopy(SAMPLE_FLOW)
            flow["settings"]["speed"] = bad_speed
            self.assert_top_error(flow, "倍速")
        for bad_loops in (-1, 1.5, True, "1"):
            flow = copy.deepcopy(SAMPLE_FLOW)
            flow["settings"]["loops"] = bad_loops
            self.assert_top_error(flow, "循环次数")
        for bad_interval in (-1, "x", True):
            flow = copy.deepcopy(SAMPLE_FLOW)
            flow["settings"]["loop_interval_ms"] = bad_interval
            self.assert_top_error(flow, "循环间隔")

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["settings"] = "bad"
        self.assert_top_error(flow, "流程设置")

        flow = copy.deepcopy(SAMPLE_FLOW)
        del flow["settings"]
        self.assertEqual(model.validate_flow(flow), [])

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["settings"] = {"speed": 0.1, "loops": 0, "loop_interval_ms": 100}
        self.assertEqual(model.validate_flow(flow), [])
        flow["settings"] = {"speed": 10, "loops": 3, "loop_interval_ms": 1.5}
        self.assertEqual(model.validate_flow(flow), [])

    def test_steps_container_errors(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["steps"] = "bad"
        self.assert_top_error(flow, "步骤列表")

        flow = copy.deepcopy(SAMPLE_FLOW)
        del flow["steps"]
        self.assert_top_error(flow, "步骤列表")

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["steps"] = [123]
        errors = model.validate_flow(flow)
        self.assertTrue(any(error.startswith("第 1 步：") for error in errors))

    def test_step_type_and_common_fields(self):
        errors = self.assert_step_error({"type": "unknown"}, "步骤类型")
        self.assertTrue(all(error.startswith("第 1 步：") for error in errors))

        errors = self.assert_step_error({"type": "mouse_move", "x": 1, "y": 2, "delay_ms": -1}, "执行前等待")
        self.assertTrue(errors[0].startswith("第 1 步（鼠标移动）："), errors)
        self.assert_step_error({"type": "mouse_move", "x": 1, "y": 2, "enabled": "yes"}, "步骤启用状态")
        self.assert_step_error({"type": "mouse_move", "x": 1, "y": 2, "comment": 5}, "注释")
        self.assert_step_error({"type": "mouse_move", "x": "a", "y": 2}, "X 坐标")
        self.assert_step_error({"type": "mouse_move", "x": 1, "y": 2.5}, "Y 坐标")

    def test_click_drag_scroll_errors(self):
        errors = self.assert_step_error({"type": "click", "x": 10}, "Y 坐标")
        self.assertTrue(errors[0].startswith("第 1 步（点击）："), errors)
        self.assert_step_error({"type": "click", "y": 10}, "X 坐标")
        errors = self.assert_step_error({"type": "click", "x": 10, "y": 20, "button": "top"}, "鼠标按键")
        self.assertTrue(errors[0].startswith("第 1 步（点击）："), errors)
        self.assert_step_error({"type": "click", "x": 10, "y": 20, "count": 3}, "点击方式")
        self.assert_step_error({"type": "click", "x": 10, "y": 20, "count": True}, "点击方式")

        # 省略 x/y 合法（在当前位置点击）
        self.assertEqual(model.validate_step({"type": "click"}), [])
        self.assertEqual(model.validate_step({"type": "click", "x": 5, "y": 6, "button": "middle", "count": 2}), [])

        self.assert_step_error({"type": "drag", "x": "a", "y": 0, "to_x": 0, "to_y": 0}, "起点 X 坐标")
        self.assert_step_error({"type": "drag", "x": 0, "y": 0, "to_x": 0, "to_y": 0, "button": "x"}, "鼠标按键")
        self.assert_step_error({"type": "drag", "x": 0, "y": 0, "to_x": 0, "to_y": 0, "duration_ms": -1}, "拖拽时长")
        self.assertEqual(model.validate_step(model.default_step("drag")), [])

        # 修饰键点击/拖拽：可选字段，空串合法，非文本/非法组合报错
        self.assertEqual(model.validate_step({"type": "click", "x": 1, "y": 2, "modifiers": "ctrl"}), [])
        self.assertEqual(model.validate_step({"type": "click", "x": 1, "y": 2, "modifiers": "ctrl+shift"}), [])
        self.assertEqual(model.validate_step({"type": "click", "x": 1, "y": 2, "modifiers": ""}), [])
        self.assertEqual(
            model.validate_step(
                {"type": "drag", "x": 0, "y": 0, "to_x": 1, "to_y": 1, "modifiers": "alt"}
            ),
            [],
        )
        self.assert_step_error({"type": "click", "x": 1, "y": 2, "modifiers": 123}, "修饰键")
        self.assert_step_error({"type": "click", "x": 1, "y": 2, "modifiers": "ctrl+a"}, "修饰键")
        self.assert_step_error({"type": "click", "x": 1, "y": 2, "modifiers": "ctrl+"}, "修饰键")
        self.assert_step_error(
            {"type": "drag", "x": 0, "y": 0, "to_x": 1, "to_y": 1, "modifiers": "unknown"},
            "修饰键",
        )

        self.assert_step_error({"type": "scroll", "dy": 1.5}, "滚动格数")
        self.assert_step_error({"type": "scroll", "dy": "1"}, "滚动格数")
        self.assertEqual(model.validate_step({"type": "scroll", "dy": -3}), [])

    def test_key_text_sleep_errors(self):
        self.assert_step_error({"type": "key", "keys": "ctrl+"}, "按键组合")
        self.assert_step_error({"type": "key", "keys": ""}, "按键组合")
        self.assert_step_error({"type": "key", "keys": 123}, "按键组合")
        self.assert_step_error({"type": "key", "keys": "ctrl+a", "action": "tap"}, "按键方式")
        self.assertEqual(model.validate_step({"type": "key", "keys": "ctrl+shift+esc", "action": "down"}), [])

        self.assert_step_error({"type": "text", "text": ""}, "要输入的文字")
        self.assert_step_error({"type": "text", "text": 123}, "要输入的文字")
        self.assertEqual(model.validate_step({"type": "text", "text": "中文AB"}), [])

        self.assert_step_error({"type": "sleep", "ms": -1}, "等待时间")
        self.assert_step_error({"type": "sleep", "ms": "100"}, "等待时间")
        self.assertEqual(model.validate_step({"type": "sleep", "ms": 0}), [])

    def test_wait_region_errors(self):
        # 默认步骤 baseline 为 None，必须不合法
        default_wait = model.default_step("wait_region")
        errors = self.assert_step_error(default_wait, "基准颜色")
        self.assertIn("5×5", errors[0])
        self.assertTrue(errors[0].startswith("第 1 步（等待区域）："), errors)

        step = make_valid_wait_step()
        self.assertEqual(model.validate_step(step), [])

        def mutate(mutator, keyword):
            candidate = copy.deepcopy(step)
            mutator(candidate)
            return self.assert_step_error(candidate, keyword)

        mutate(lambda s: s["region"].__setitem__("w", 4), "区域宽度")
        mutate(lambda s: s["region"].__setitem__("w", 1001), "区域宽度")
        mutate(lambda s: s["region"].__setitem__("h", 4), "区域高度")
        mutate(lambda s: s["region"].__setitem__("h", 1001), "区域高度")
        mutate(lambda s: s["region"].__setitem__("x", -1), "区域左上角 X")
        mutate(lambda s: s["region"].__setitem__("y", -1), "区域左上角 Y")
        mutate(lambda s: s["region"].pop("w"), "区域宽度")
        mutate(lambda s: s.__setitem__("region", "bad"), "区域")
        mutate(lambda s: s.pop("region"), "区域")

        mutate(lambda s: s.__setitem__("baseline", copy.deepcopy(VALID_BASELINE[:4])), "基准颜色")
        mutate(lambda s: s.__setitem__("baseline", [row + ["#FFFFFF"] for row in VALID_BASELINE]), "基准颜色")
        mutate(lambda s: s.__setitem__("baseline", None), "基准颜色")

        def bad_color(s):
            baseline = copy.deepcopy(VALID_BASELINE)
            baseline[0][0] = "#GGGGGG"
            s["baseline"] = baseline

        mutate(bad_color, "基准颜色")

        def short_color(s):
            baseline = copy.deepcopy(VALID_BASELINE)
            baseline[1][1] = "#FFF"
            s["baseline"] = baseline

        mutate(short_color, "基准颜色")

        mutate(lambda s: s.__setitem__("mode", "other"), "等待模式")
        mutate(lambda s: s.__setitem__("tolerance", 256), "颜色容差")
        mutate(lambda s: s.__setitem__("tolerance", -1), "颜色容差")
        mutate(lambda s: s.__setitem__("min_match_ratio", 1.2), "最低匹配比例")
        mutate(lambda s: s.__setitem__("min_match_ratio", -0.1), "最低匹配比例")
        mutate(lambda s: s.__setitem__("stable_hits", 0), "连续命中次数")
        mutate(lambda s: s.__setitem__("poll_ms", 9), "轮询间隔")
        mutate(lambda s: s.__setitem__("timeout_ms", 0), "超时时间")
        mutate(lambda s: s.__setitem__("on_timeout", "ignore"), "超时处理")

        # 合法边界值
        candidate = copy.deepcopy(step)
        candidate.update({
            "mode": "not_match",
            "tolerance": 0,
            "min_match_ratio": 1,
            "stable_hits": 1,
            "poll_ms": 10,
            "timeout_ms": 1,
            "on_timeout": "continue",
        })
        self.assertEqual(model.validate_step(candidate), [])
        candidate["region"] = {"x": 0, "y": 0, "w": 5, "h": 1000}
        candidate["tolerance"] = 255
        candidate["min_match_ratio"] = 0
        self.assertEqual(model.validate_step(candidate), [])

    def test_wait_conditions_errors(self):
        step = make_valid_wait_conditions_step()
        self.assertEqual(model.validate_step(step), [])

        default_step = model.default_step("wait_conditions")
        errors = self.assert_step_error(default_step, "至少需要 1 个条件")
        self.assertTrue(errors[0].startswith("第 1 步（多条件等待）："), errors)

        def mutate(mutator, keyword):
            candidate = copy.deepcopy(step)
            mutator(candidate)
            return self.assert_step_error(candidate, keyword)

        mutate(lambda s: s.pop("conditions"), "条件列表必须是列表")
        mutate(lambda s: s.__setitem__("conditions", "bad"), "条件列表必须是列表")
        mutate(lambda s: s.__setitem__("conditions", []), "至少需要 1 个条件")
        mutate(
            lambda s: s.__setitem__("conditions", [copy.deepcopy(s["conditions"][0])] * 21),
            "最多支持 20 个条件",
        )
        mutate(lambda s: s["conditions"].__setitem__(0, "bad"), "条件 1：条件必须是对象")

        def cond_error(mutator, keyword, cond_index=0):
            candidate = copy.deepcopy(step)
            mutator(candidate["conditions"][cond_index])
            errors = self.assert_step_error(candidate, keyword)
            self.assertTrue(
                any(("条件 %d：" % (cond_index + 1)) in error for error in errors), errors
            )
            return errors

        cond_error(lambda c: c.pop("region"), "区域必须是对象")
        cond_error(lambda c: c.__setitem__("region", "bad"), "区域必须是对象")
        cond_error(lambda c: c["region"].__setitem__("w", 4), "区域宽度")
        cond_error(lambda c: c["region"].__setitem__("w", 1001), "区域宽度")
        cond_error(lambda c: c["region"].__setitem__("h", 4), "区域高度")
        cond_error(lambda c: c["region"].__setitem__("h", 1001), "区域高度")
        cond_error(lambda c: c["region"].__setitem__("x", -1), "区域左上角 X")
        cond_error(lambda c: c["region"].__setitem__("y", -1), "区域左上角 Y")
        cond_error(lambda c: c.__setitem__("mode", "other"), "等待模式")
        cond_error(lambda c: c.__setitem__("baseline", None), "基准颜色")
        cond_error(lambda c: c.__setitem__("tolerance", 256), "颜色容差")
        cond_error(lambda c: c.__setitem__("tolerance", -1), "颜色容差")
        cond_error(lambda c: c.__setitem__("min_match_ratio", 1.2), "最低匹配比例")
        cond_error(lambda c: c.__setitem__("min_match_ratio", -0.1), "最低匹配比例")
        cond_error(lambda c: c.__setitem__("stable_hits", 0), "连续命中次数")
        # 第二个条件独立校验，错误前缀为“条件 2：”
        cond_error(lambda c: c.__setitem__("mode", "other"), "等待模式", cond_index=1)

        mutate(lambda s: s.__setitem__("poll_ms", 9), "轮询间隔")
        mutate(lambda s: s.__setitem__("poll_ms", "100"), "轮询间隔")
        mutate(lambda s: s.__setitem__("timeout_ms", 0), "超时时间")
        mutate(lambda s: s.__setitem__("on_timeout", "ignore"), "超时处理")
        mutate(lambda s: s.__setitem__("on_match", "other"), "满足后处理")
        mutate(lambda s: s.__setitem__("target_flow", 123), "调用动作流路径必须是文本")
        mutate(
            lambda s: s.update({"on_match": "call_flow", "target_flow": ""}),
            "调用其他动作流时必须填写动作流路径",
        )
        mutate(
            lambda s: s.update({"on_match": "call_flow", "target_flow": "   "}),
            "调用其他动作流时必须填写动作流路径",
        )

        # 合法边界：20 个条件、call_flow 带路径、默认字段可省略
        candidate = copy.deepcopy(step)
        candidate["conditions"] = [
            make_valid_condition() for _ in range(model.MAX_CONDITIONS)
        ]
        candidate.update({"on_match": "call_flow", "target_flow": "b.macro.json"})
        self.assertEqual(model.validate_step(candidate), [])
        candidate["conditions"][0] = {
            "region": {"x": 0, "y": 0, "w": 5, "h": 1000},
            "baseline": copy.deepcopy(VALID_BASELINE),
        }
        self.assertEqual(model.validate_step(candidate), [])

    def test_stop_playback_validation(self):
        self.assertEqual(model.validate_step({"type": "stop_playback"}), [])
        self.assertEqual(
            model.validate_step({"type": "stop_playback", "comment": "结束", "delay_ms": 5}),
            [],
        )
        self.assert_step_error({"type": "stop_playback", "delay_ms": -1}, "执行前等待")
        self.assert_step_error({"type": "stop_playback", "enabled": "yes"}, "步骤启用状态")

    def test_index_prefix_and_collect_all(self):
        errors = model.validate_step({"type": "sleep", "ms": -5}, 2)
        self.assertTrue(errors)
        for error in errors:
            self.assertTrue(error.startswith("第 3 步（固定等待）："), error)

        step = {
            "type": "click",
            "x": 10,
            "y": 20,
            "button": "top",
            "count": 3,
            "delay_ms": -1,
            "enabled": "yes",
        }
        errors = model.validate_step(step, 0)
        joined = "\n".join(errors)
        self.assertEqual(len(errors), 4, joined)
        for error in errors:
            self.assertTrue(error.startswith("第 1 步（点击）："), error)
        for keyword in ("鼠标按键", "点击方式", "执行前等待", "步骤启用状态"):
            self.assertIn(keyword, joined)

        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["steps"] = [
            {"type": "sleep", "ms": -1},
            {"type": "scroll", "dy": "x"},
            {"type": "unknown"},
        ]
        errors = model.validate_flow(flow)
        self.assertTrue(any(error.startswith("第 1 步（固定等待）：") for error in errors))
        self.assertTrue(any(error.startswith("第 2 步（滚轮）：") for error in errors))
        self.assertTrue(any(error.startswith("第 3 步：") for error in errors))


class TestFlowIO(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="macro_model_test_")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_save_and_load_roundtrip(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        path = os.path.join(self.tmpdir, "flow.json")
        model.save_flow(path, flow)
        loaded = model.load_flow(path)
        self.assertEqual(loaded, flow)
        with open(path, "rb") as handle:
            raw = handle.read()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        text = raw.decode("utf-8")
        self.assertEqual(text, model.format_flow_text(flow))
        self.assertTrue(raw.endswith(b"\n"))
        self.assertEqual(os.listdir(self.tmpdir), ["flow.json"])

    def test_saved_text_has_numbered_step_lines_and_comment_first(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        # 故意把 comment 放在步骤字典末尾，保存时仍应排到最前面
        flow["steps"][0] = {"type": "click", "x": 860, "y": 180, "comment": "点击查询"}
        path = os.path.join(self.tmpdir, "flow.macro.json")
        model.save_flow(path, flow)
        with open(path, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        step_lines = [line for line in lines if line.lstrip().startswith("<")]
        self.assertEqual(len(step_lines), len(flow["steps"]))
        self.assertTrue(step_lines[0].startswith('    <1> {"comment": "点击查询", "type": "click"'))
        self.assertTrue(step_lines[1].startswith("    <2> "))
        self.assertTrue(step_lines[-1].startswith("    <%d> " % len(flow["steps"])))
        self.assertTrue(step_lines[0].endswith(","))
        self.assertFalse(step_lines[-1].endswith(","))
        # 每个步骤只占一行（不会出现多行缩进的步骤对象）
        for line in step_lines:
            self.assertIn("{", line)
            self.assertTrue(line.rstrip().endswith("}") or line.rstrip().endswith("},"))
        # 非步骤顶层字段保持缩进 JSON
        self.assertIn('  "format": "macro-flow",', lines)
        self.assertIn('  "steps": [', lines)
        self.assertIn("  ]", lines)

    def test_save_does_not_mutate_step_key_order(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        flow["steps"] = [{"type": "sleep", "ms": 10, "comment": "等待"}]
        before = list(flow["steps"][0].keys())
        model.save_flow(os.path.join(self.tmpdir, "order.macro.json"), flow)
        self.assertEqual(list(flow["steps"][0].keys()), before)

    def test_load_accepts_plain_json_and_strips_step_markers(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        # 旧版纯 JSON（无 <N> 标记）仍可加载
        plain_path = os.path.join(self.tmpdir, "plain.json")
        with open(plain_path, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(flow, ensure_ascii=False, indent=2))
        self.assertEqual(model.load_flow(plain_path), flow)
        # 带 <N> 标记（含多余空格、错乱序号）也可加载，标记不进入数据
        marked = model.format_flow_text(flow).replace("<1>", "<99>").replace(
            "    <2>", "      <2>"
        )
        marked_path = os.path.join(self.tmpdir, "marked.json")
        with open(marked_path, "w", encoding="utf-8") as handle:
            handle.write(marked)
        loaded = model.load_flow(marked_path)
        self.assertEqual(loaded, flow)
        for step in loaded["steps"]:
            self.assertFalse(any(isinstance(k, str) and k.startswith("<") for k in step))

    def test_load_with_bom(self):
        flow = copy.deepcopy(SAMPLE_FLOW)
        path = os.path.join(self.tmpdir, "bom.json")
        text = json.dumps(flow, ensure_ascii=False, indent=2)
        with open(path, "wb") as handle:
            handle.write(b"\xef\xbb\xbf" + text.encode("utf-8"))
        self.assertEqual(model.load_flow(path), flow)

    def test_load_bad_json_and_invalid_structure(self):
        bad_json_path = os.path.join(self.tmpdir, "bad.json")
        with open(bad_json_path, "w", encoding="utf-8") as handle:
            handle.write("{not valid json")
        with self.assertRaises(model.FlowError) as ctx:
            model.load_flow(bad_json_path)
        self.assertIn("JSON", str(ctx.exception))
        self.assertTrue(ctx.exception.errors)

        invalid_path = os.path.join(self.tmpdir, "invalid.json")
        with open(invalid_path, "w", encoding="utf-8") as handle:
            json.dump({"format": "wrong", "version": 2, "steps": "x"}, handle)
        with self.assertRaises(model.FlowError) as ctx:
            model.load_flow(invalid_path)
        joined = "；".join(ctx.exception.errors)
        self.assertIn("格式标识", joined)
        self.assertIn("版本号", joined)
        self.assertIn("步骤列表", joined)
        self.assertEqual(str(ctx.exception), "；".join(ctx.exception.errors))

    def test_save_rejects_invalid_and_keeps_original(self):
        path = os.path.join(self.tmpdir, "flow.json")
        valid = copy.deepcopy(SAMPLE_FLOW)
        model.save_flow(path, valid)
        with open(path, "rb") as handle:
            original = handle.read()

        invalid = copy.deepcopy(SAMPLE_FLOW)
        invalid["version"] = 9
        with self.assertRaises(model.FlowError) as ctx:
            model.save_flow(path, invalid)
        self.assertTrue(any("版本号" in error for error in ctx.exception.errors))
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), original)
        self.assertEqual(os.listdir(self.tmpdir), ["flow.json"])


class TestAccessors(unittest.TestCase):
    def test_get_settings(self):
        self.assertEqual(model.get_settings({}), model.DEFAULT_SETTINGS)
        flow = {"settings": {"speed": 2.0}}
        settings = model.get_settings(flow)
        self.assertEqual(settings, {"speed": 2.0, "loops": 1, "loop_interval_ms": 0})
        self.assertIsNot(settings, flow["settings"])
        settings["loops"] = 9
        self.assertEqual(model.DEFAULT_SETTINGS["loops"], 1)

    def test_wait_params(self):
        defaults = model.wait_params({})
        self.assertEqual(defaults, model.WAIT_DEFAULTS)
        self.assertIsNot(defaults, model.WAIT_DEFAULTS)
        step = {"type": "wait_region", "mode": "not_match", "tolerance": 20, "unknown": 1}
        params = model.wait_params(step)
        self.assertEqual(set(params.keys()), set(model.WAIT_DEFAULTS.keys()))
        self.assertEqual(params["mode"], "not_match")
        self.assertEqual(params["tolerance"], 20)
        self.assertEqual(params["poll_ms"], 100)
        self.assertNotIn("unknown", params)

    def test_condition_and_multi_wait_params(self):
        self.assertEqual(
            model.condition_params({}),
            {
                "mode": "match",
                "tolerance": 12,
                "min_match_ratio": 0.9,
                "stable_hits": 2,
            },
        )
        condition = {"mode": "not_match", "tolerance": 20, "unknown": 1}
        params = model.condition_params(condition)
        self.assertEqual(
            set(params.keys()),
            {"mode", "tolerance", "min_match_ratio", "stable_hits"},
        )
        self.assertEqual(params["mode"], "not_match")
        self.assertEqual(params["tolerance"], 20)
        self.assertNotIn("unknown", params)

        defaults = model.multi_wait_params({})
        self.assertEqual(
            defaults,
            {
                "poll_ms": 100,
                "timeout_ms": 1800000,
                "on_timeout": "fail",
                "on_match": "continue",
                "target_flow": "",
            },
        )
        self.assertIsNot(defaults, model.WAIT_DEFAULTS)
        step = {
            "poll_ms": 50,
            "timeout_ms": 1000,
            "on_timeout": "continue",
            "on_match": "call_flow",
            "target_flow": "b.macro.json",
            "unknown": 1,
        }
        params = model.multi_wait_params(step)
        self.assertEqual(params["poll_ms"], 50)
        self.assertEqual(params["timeout_ms"], 1000)
        self.assertEqual(params["on_timeout"], "continue")
        self.assertEqual(params["on_match"], "call_flow")
        self.assertEqual(params["target_flow"], "b.macro.json")
        self.assertNotIn("unknown", params)
        self.assertEqual(model.multi_wait_params({"target_flow": 123})["target_flow"], "")

    def test_delay_and_enabled(self):
        self.assertEqual(model.get_delay_ms({}), 0.0)
        self.assertEqual(model.get_delay_ms({"delay_ms": 150}), 150.0)
        self.assertIsInstance(model.get_delay_ms({"delay_ms": 150}), float)
        self.assertTrue(model.is_enabled({}))
        self.assertFalse(model.is_enabled({"enabled": False}))
        self.assertTrue(model.is_enabled({"enabled": True}))


class TestConfig(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="macro_config_test_")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_ensure_config_creates_default_ini(self):
        with mock.patch.object(model, "config_dir", return_value=self.tmpdir):
            ini_path = model.ini_path()
            self.assertEqual(ini_path, os.path.join(self.tmpdir, "macro.ini"))
            self.assertEqual(
                model.log_path(),
                os.path.join(self.tmpdir, "macro.log"),
            )
            self.assertFalse(os.path.exists(ini_path))
            config = model.ensure_config()
            self.assertTrue(os.path.exists(ini_path))
            with open(ini_path, "r", encoding="utf-8") as handle:
                content = handle.read()
            self.assertIn("[hotkeys]", content)
            self.assertIn("[record]", content)
            self.assertIn("[ui]", content)
            self.assertIn("[playback]", content)
            self.assertIn("[safety]", content)
            self.assertIn("record = Ctrl+Alt+F9", content)
            self.assertIn("play = Ctrl+Alt+F10", content)
            self.assertIn("wait_at_cursor = Shift+Ctrl+Alt+C", content)
            self.assertIn("mouse_path = 0", content)
            self.assertIn("condition_size = 40x40", content)
            self.assertIn("last_file =", content)
            self.assertIn("theme = light", content)
            self.assertIn("font_scale = 1.0", content)
            self.assertIn("always_on_top = 0", content)
            self.assertIn("window_geometry =", content)
            self.assertIn("countdown_ms = 3000", content)
            self.assertIn("esc_stop = 1", content)
            self.assertIn("esc_double_ms = 2000", content)
            # 段顺序固定：hotkeys → record → ui → playback → safety
            positions = [
                content.index("[%s]" % section)
                for section in ("hotkeys", "record", "ui", "playback", "safety")
            ]
            self.assertEqual(positions, sorted(positions))
            self.assertTrue(content.endswith("\n"))
            self.assertEqual(
                config,
                {
                    "hotkeys": {
                        "record": "Ctrl+Alt+F9",
                        "play": "Ctrl+Alt+F10",
                        "wait_at_cursor": "Shift+Ctrl+Alt+C",
                    },
                    "record": {"mouse_path": "0", "condition_size": "40x40"},
                    "ui": {
                        "last_file": "",
                        "theme": "light",
                        "font_scale": "1.0",
                        "always_on_top": "0",
                        "window_geometry": "",
                    },
                    "playback": {"countdown_ms": "3000"},
                    "safety": {"esc_stop": "1", "esc_double_ms": "2000"},
                },
            )
            for section in config.values():
                for value in section.values():
                    self.assertIsInstance(value, str)
            # 第二次调用不覆盖已有文件且结果一致
            with open(ini_path, "w", encoding="utf-8") as handle:
                handle.write("[hotkeys]\nrecord = Ctrl+F1\n")
            self.assertEqual(model.ensure_config()["hotkeys"]["record"], "Ctrl+F1")

    def test_load_config_fills_defaults(self):
        path = os.path.join(self.tmpdir, "partial.ini")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("[hotkeys]\nrecord = Ctrl+F1\n")
        config = model.load_config(path)
        self.assertEqual(config["hotkeys"]["record"], "Ctrl+F1")
        self.assertEqual(config["hotkeys"]["play"], "Ctrl+Alt+F10")
        self.assertEqual(config["hotkeys"]["wait_at_cursor"], "Shift+Ctrl+Alt+C")
        self.assertEqual(config["record"]["mouse_path"], "0")
        self.assertEqual(config["record"]["condition_size"], "40x40")
        self.assertEqual(config["ui"]["last_file"], "")
        self.assertEqual(config["ui"]["theme"], "light")
        self.assertEqual(config["ui"]["font_scale"], "1.0")
        self.assertEqual(config["ui"]["always_on_top"], "0")
        self.assertEqual(config["ui"]["window_geometry"], "")
        self.assertEqual(config["playback"]["countdown_ms"], "3000")
        self.assertEqual(config["safety"]["esc_stop"], "1")
        self.assertEqual(config["safety"]["esc_double_ms"], "2000")
        for section in config.values():
            for value in section.values():
                self.assertIsInstance(value, str)
        # 文件不存在时也返回完整默认值
        missing = model.load_config(os.path.join(self.tmpdir, "missing.ini"))
        self.assertEqual(missing["hotkeys"]["record"], "Ctrl+Alt+F9")

    def test_load_config_upgrades_legacy_ini(self):
        path = os.path.join(self.tmpdir, "legacy.ini")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                "[hotkeys]\nrecord = Ctrl+F9\nplay = Ctrl+F10\n"
                "wait_at_cursor = Shift+Ctrl+Alt+C\n\n"
                "[record]\nmouse_path = 1\ncondition_size = 60x20\n\n"
                "[ui]\nlast_file = C:\\flows\\demo.json\n"
            )
        config = model.load_config(path)
        self.assertEqual(config["record"]["mouse_path"], "1")
        self.assertEqual(config["record"]["condition_size"], "60x20")
        self.assertEqual(config["ui"]["last_file"], "C:\\flows\\demo.json")
        self.assertEqual(config["ui"]["theme"], "light")
        self.assertEqual(config["ui"]["font_scale"], "1.0")
        self.assertEqual(config["ui"]["always_on_top"], "0")
        self.assertEqual(config["ui"]["window_geometry"], "")
        self.assertEqual(config["playback"]["countdown_ms"], "3000")
        self.assertEqual(config["safety"], {"esc_stop": "1", "esc_double_ms": "2000"})
        # 未知段与未知键仍被忽略
        self.assertNotIn("unknown", config)
        self.assertNotIn("extra", config["ui"])

    def test_save_config_writes_all_keys(self):
        config = {
            "hotkeys": {
                "record": "Ctrl+F5",
                "play": "Ctrl+F6",
                "wait_at_cursor": "Ctrl+F7",
            },
            "record": {"mouse_path": "1", "condition_size": "60x20"},
            "ui": {
                "last_file": "C:\\flows\\demo.json",
                "theme": "dark",
                "font_scale": "1.25",
                "always_on_top": "1",
                "window_geometry": "640x380+10+20",
            },
            "playback": {"countdown_ms": "0"},
            "safety": {"esc_stop": "0", "esc_double_ms": "1500"},
        }
        with mock.patch.object(model, "config_dir", return_value=self.tmpdir):
            model.save_config(config)
            path = model.ini_path()
            with open(path, "r", encoding="utf-8") as handle:
                content = handle.read()
            self.assertIn("[hotkeys]", content)
            self.assertIn("[record]", content)
            self.assertIn("[ui]", content)
            self.assertIn("[playback]", content)
            self.assertIn("[safety]", content)
            self.assertEqual(model.load_config(), config)
            self.assertEqual(os.listdir(self.tmpdir), ["macro.ini"])

    def test_save_config_fills_missing_keys_with_defaults(self):
        config = {
            "hotkeys": {"record": "Ctrl+F5"},
            "ui": {"last_file": "C:\\flows\\demo.json"},
        }
        path = os.path.join(self.tmpdir, "macro.ini")
        model.save_config(config, path)
        loaded = model.load_config(path)
        self.assertEqual(loaded["hotkeys"]["record"], "Ctrl+F5")
        self.assertEqual(loaded["hotkeys"]["play"], "Ctrl+Alt+F10")
        self.assertEqual(loaded["ui"]["last_file"], "C:\\flows\\demo.json")
        self.assertEqual(loaded["ui"]["theme"], "light")
        self.assertEqual(loaded["playback"]["countdown_ms"], "3000")
        self.assertEqual(loaded["safety"]["esc_double_ms"], "2000")

    def test_hotkeys_from_config(self):
        self.assertEqual(model.hotkeys_from_config({}), model.DEFAULT_HOTKEYS)
        self.assertEqual(
            model.hotkeys_from_config({"hotkeys": {"record": "Ctrl+F1"}}),
            {
                "record": "Ctrl+F1",
                "play": "Ctrl+Alt+F10",
                "wait_at_cursor": "Shift+Ctrl+Alt+C",
            },
        )
        self.assertEqual(
            model.hotkeys_from_config({"hotkeys": {"record": "", "play": "Ctrl+F2"}}),
            {
                "record": "Ctrl+Alt+F9",
                "play": "Ctrl+F2",
                "wait_at_cursor": "Shift+Ctrl+Alt+C",
            },
        )

    def test_parse_condition_size(self):
        self.assertEqual(model.parse_condition_size("40x30"), (40, 30))
        self.assertEqual(model.parse_condition_size("40X30"), (40, 30))
        self.assertEqual(model.parse_condition_size("40*30"), (40, 30))
        self.assertEqual(model.parse_condition_size("60×20"), (60, 20))
        self.assertEqual(model.parse_condition_size("5x999"), (10, 400))
        self.assertEqual(model.parse_condition_size("999x5"), (400, 10))
        self.assertEqual(model.parse_condition_size("40x40"), (40, 40))
        self.assertEqual(model.parse_condition_size("abc"), (40, 40))
        self.assertEqual(model.parse_condition_size(""), (40, 40))
        self.assertEqual(model.parse_condition_size(None), (40, 40))
        self.assertEqual(model.parse_condition_size(" 40 x 30 "), (40, 30))

    def test_app_dir_and_config_dir(self):
        with mock.patch.object(sys, "frozen", True, create=True):
            with mock.patch.object(sys, "executable", os.path.join(self.tmpdir, "macro.exe")):
                self.assertEqual(model.app_dir(), self.tmpdir)
        with mock.patch.object(model, "app_dir", return_value=self.tmpdir):
            self.assertEqual(model.config_dir(), self.tmpdir)

        fallback_root = os.path.join(self.tmpdir, "appdata")
        os.makedirs(fallback_root)
        with mock.patch.object(model, "app_dir", return_value=os.path.join(self.tmpdir, "missing_dir")):
            with mock.patch.dict(os.environ, {"APPDATA": fallback_root}):
                result = model.config_dir()
                self.assertEqual(result, os.path.join(fallback_root, "macro"))
                self.assertTrue(os.path.isdir(result))


class TestConfigNormalizers(unittest.TestCase):
    """配置归一化函数：合法值按规则解析，非法值一律回默认且不抛异常。"""

    def make_config(self, **ui):
        base = model._default_config()
        base["ui"].update(ui)
        return base

    def test_ui_theme(self):
        self.assertEqual(model.ui_theme(self.make_config(theme="dark")), "dark")
        self.assertEqual(model.ui_theme(self.make_config(theme=" DARK ")), "dark")
        self.assertEqual(model.ui_theme(self.make_config(theme="Light")), "light")
        for bad in ("", "blue", "深色", None, 1):
            self.assertEqual(model.ui_theme(self.make_config(theme=bad)), "light")
        self.assertEqual(model.ui_theme({}), "light")
        self.assertEqual(model.ui_theme(None), "light")

    def test_ui_font_scale(self):
        self.assertEqual(model.ui_font_scale(self.make_config(font_scale="1")), 1.0)
        self.assertEqual(model.ui_font_scale(self.make_config(font_scale="1.0")), 1.0)
        self.assertEqual(model.ui_font_scale(self.make_config(font_scale="1.25")), 1.25)
        self.assertEqual(model.ui_font_scale(self.make_config(font_scale="1.5")), 1.5)
        self.assertEqual(model.ui_font_scale(self.make_config(font_scale="125%")), 1.25)
        self.assertEqual(model.ui_font_scale(self.make_config(font_scale="150%")), 1.5)
        for bad in ("", "abc", "2", "0", "-1", "1.1", "nan", "inf", None):
            self.assertEqual(
                model.ui_font_scale(self.make_config(font_scale=bad)), 1.0, bad
            )
        self.assertEqual(model.ui_font_scale({}), 1.0)

    def test_ui_always_on_top(self):
        for good in ("1", "true", "TRUE", "Yes", "on", " 1 "):
            self.assertTrue(model.ui_always_on_top(self.make_config(always_on_top=good)), good)
        for bad in ("", "0", "false", "no", "off", "2", "abc", None):
            self.assertFalse(
                model.ui_always_on_top(self.make_config(always_on_top=bad)), bad
            )
        self.assertFalse(model.ui_always_on_top({}))

    def test_ui_window_geometry(self):
        self.assertEqual(
            model.ui_window_geometry(self.make_config(window_geometry=" 640x380+10+20 ")),
            "640x380+10+20",
        )
        self.assertEqual(model.ui_window_geometry(self.make_config(window_geometry="")), "")
        self.assertEqual(model.ui_window_geometry(self.make_config(window_geometry=None)), "")
        self.assertEqual(model.ui_window_geometry({}), "")

    def test_playback_countdown_ms(self):
        def with_countdown(value):
            config = model._default_config()
            config["playback"]["countdown_ms"] = value
            return config

        self.assertEqual(model.playback_countdown_ms(with_countdown("0")), 0)
        self.assertEqual(model.playback_countdown_ms(with_countdown("1500")), 1500)
        self.assertEqual(model.playback_countdown_ms(with_countdown("10000")), 10000)
        for bad in ("", "abc", "-1", "10001", "1.5", "1e3", None):
            self.assertEqual(model.playback_countdown_ms(with_countdown(bad)), 3000, bad)
        self.assertEqual(model.playback_countdown_ms({}), 3000)

    def test_safety_settings(self):
        def with_safety(esc_stop=None, esc_double_ms=None):
            config = model._default_config()
            if esc_stop is not None:
                config["safety"]["esc_stop"] = esc_stop
            if esc_double_ms is not None:
                config["safety"]["esc_double_ms"] = esc_double_ms
            return config

        self.assertEqual(
            model.safety_settings(with_safety()), {"enabled": True, "double_ms": 2000}
        )
        self.assertEqual(
            model.safety_settings(with_safety("0", "500")),
            {"enabled": False, "double_ms": 500},
        )
        self.assertEqual(
            model.safety_settings(with_safety("yes", "5000")),
            {"enabled": True, "double_ms": 5000},
        )
        for bad in ("", "abc", "499", "5001", "-1", "2.5", "1_000"):
            self.assertEqual(
                model.safety_settings(with_safety("1", bad))["double_ms"], 2000, bad
            )
        self.assertEqual(model.safety_settings({}), {"enabled": True, "double_ms": 2000})
        self.assertEqual(model.safety_settings(None), {"enabled": True, "double_ms": 2000})

    def test_normalizers_never_raise_on_broken_config(self):
        broken = {"ui": "bad", "playback": [], "safety": None}
        self.assertEqual(model.ui_theme(broken), "light")
        self.assertEqual(model.ui_font_scale(broken), 1.0)
        self.assertFalse(model.ui_always_on_top(broken))
        self.assertEqual(model.ui_window_geometry(broken), "")
        self.assertEqual(model.playback_countdown_ms(broken), 3000)
        self.assertEqual(
            model.safety_settings(broken), {"enabled": True, "double_ms": 2000}
        )


class TestRunLogger(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="macro_logger_test_")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_info_and_step_lines(self):
        log_path = os.path.join(self.tmpdir, "nested", "logs", "macro.log")
        logger = model.RunLogger(log_path)
        try:
            logger.info("开始回放")
            logger.step(3, "click", 12.34, "OK")
            logger.step(4, "wait_region", 250.0, "OK", extra="匹配 25/25=1.00 尝试 3")
            logger.info("中文消息")
        finally:
            logger.close()
        with open(log_path, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(len(lines), 4)
        timestamp = r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}"
        self.assertRegex(lines[0], r"^%s 信息 开始回放$" % timestamp)
        self.assertRegex(lines[1], r"^%s 步骤 3 点击 耗时=12\.3 毫秒 结果=成功$" % timestamp)
        self.assertRegex(
            lines[2],
            r"^%s 步骤 4 等待区域 耗时=250\.0 毫秒 结果=成功 说明=匹配 25/25=1\.00 尝试 3$"
            % timestamp,
        )
        self.assertRegex(lines[3], r"^%s 信息 中文消息$" % timestamp)

    def test_close_is_idempotent_and_safe(self):
        log_path = os.path.join(self.tmpdir, "macro.log")
        logger = model.RunLogger(log_path)
        logger.info("第一条")
        logger.close()
        logger.close()
        logger.info("关闭后的消息")
        logger.step(1, "sleep", 1.0, "OK")
        with open(log_path, "r", encoding="utf-8") as handle:
            content = handle.read()
        self.assertIn("第一条", content)
        self.assertNotIn("关闭后的消息", content)
        self.assertEqual(len(content.splitlines()), 1)

    def test_rotation_when_file_reaches_one_megabyte(self):
        log_path = os.path.join(self.tmpdir, "macro.log")
        backup_path = log_path + ".1"
        with open(log_path, "wb") as handle:
            handle.write(b"x" * (1024 * 1024))
        with open(backup_path, "w", encoding="utf-8") as handle:
            handle.write("旧的备份")
        logger = model.RunLogger(log_path)
        try:
            logger.info("新日志")
        finally:
            logger.close()
        self.assertTrue(os.path.exists(backup_path))
        self.assertEqual(os.path.getsize(backup_path), 1024 * 1024)
        with open(backup_path, "rb") as handle:
            self.assertEqual(handle.read(1), b"x")
        with open(log_path, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("信息 新日志", lines[0])

        # 追加不轮转的情况
        logger2 = model.RunLogger(log_path)
        try:
            logger2.info("第二条")
        finally:
            logger2.close()
        with open(log_path, "r", encoding="utf-8") as handle:
            lines = handle.read().splitlines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(os.path.getsize(backup_path), 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
