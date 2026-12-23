# -*- coding: utf-8 -*-
"""display.py 的纯逻辑测试：中文映射、反向转换与列表行摘要。"""
import os
import sys
import unittest

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import display  # noqa: E402


class TestLabels(unittest.TestCase):
    def test_step_type_labels(self):
        expected = {
            "mouse_move": "鼠标移动",
            "click": "点击",
            "drag": "拖拽",
            "scroll": "滚轮",
            "key": "按键",
            "text": "输入文本",
            "sleep": "固定等待",
            "wait_region": "等待区域",
            "wait_conditions": "多条件等待",
            "stop_playback": "终止回放",
        }
        self.assertEqual(display.STEP_TYPE_LABELS, expected)
        self.assertEqual(
            display.STEP_TYPES_ORDER,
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
        for value, label in expected.items():
            self.assertEqual(display.step_type_label(value), label)
        self.assertEqual(display.step_type_label("mystery"), "mystery")

    def test_step_type_from_label(self):
        for value, label in display.STEP_TYPE_LABELS.items():
            self.assertEqual(display.step_type_from_label(label), value)
            self.assertEqual(display.step_type_from_label(value), value)
        self.assertEqual(display.step_type_from_label(" 点击 "), "click")
        self.assertIsNone(display.step_type_from_label("未知类型"))
        self.assertIsNone(display.step_type_from_label(""))
        self.assertIsNone(display.step_type_from_label(None))

    def test_button_labels(self):
        self.assertEqual(display.BUTTON_LABELS, {"left": "左键", "right": "右键", "middle": "中键"})
        for value, label in display.BUTTON_LABELS.items():
            self.assertEqual(display.button_label(value), label)
            self.assertEqual(display.button_from_label(label), value)
            self.assertEqual(display.button_from_label(value), value)
        self.assertEqual(display.button_label("top"), "top")
        self.assertIsNone(display.button_from_label("滚轮键"))
        self.assertIsNone(display.button_from_label(""))

    def test_action_labels(self):
        self.assertEqual(display.ACTION_LABELS, {"press": "按下", "down": "按住", "up": "松开"})
        for value, label in display.ACTION_LABELS.items():
            self.assertEqual(display.action_label(value), label)
            self.assertEqual(display.action_from_label(label), value)
            self.assertEqual(display.action_from_label(value), value)
        self.assertEqual(display.action_label("tap"), "tap")
        self.assertIsNone(display.action_from_label("点一下"))

    def test_mode_labels(self):
        self.assertEqual(display.MODE_LABELS, {"match": "匹配基准", "not_match": "等待消失"})
        for value, label in display.MODE_LABELS.items():
            self.assertEqual(display.mode_label(value), label)
            self.assertEqual(display.mode_from_label(label), value)
            self.assertEqual(display.mode_from_label(value), value)
        self.assertEqual(display.mode_label("other"), "other")
        self.assertIsNone(display.mode_from_label("不存在"))

    def test_on_timeout_labels(self):
        self.assertEqual(
            display.ON_TIMEOUT_LABELS, {"fail": "超时后停止", "continue": "超时后继续"}
        )
        for value, label in display.ON_TIMEOUT_LABELS.items():
            self.assertEqual(display.on_timeout_label(value), label)
            self.assertEqual(display.on_timeout_from_label(label), value)
            self.assertEqual(display.on_timeout_from_label(value), value)
        self.assertEqual(display.on_timeout_label("ignore"), "ignore")
        self.assertIsNone(display.on_timeout_from_label("忽略"))

    def test_on_match_labels(self):
        self.assertEqual(
            display.ON_MATCH_LABELS,
            {"continue": "继续本工作流", "call_flow": "调用其他动作流"},
        )
        for value, label in display.ON_MATCH_LABELS.items():
            self.assertEqual(display.on_match_label(value), label)
            self.assertEqual(display.on_match_from_label(label), value)
            self.assertEqual(display.on_match_from_label(value), value)
        self.assertEqual(display.on_match_label("other"), "other")
        self.assertIsNone(display.on_match_from_label("不知道"))

    def test_click_count_labels(self):
        self.assertEqual(display.click_count_label(1), "单击")
        self.assertEqual(display.click_count_label(2), "双击")
        self.assertEqual(display.click_count_label("1"), "单击")
        self.assertEqual(display.click_count_label(3), "3")
        self.assertEqual(display.click_count_from_label("单击"), 1)
        self.assertEqual(display.click_count_from_label("双击"), 2)
        self.assertEqual(display.click_count_from_label("1"), 1)
        self.assertEqual(display.click_count_from_label("2"), 2)
        self.assertEqual(display.click_count_from_label(1), 1)
        self.assertEqual(display.click_count_from_label(2), 2)
        self.assertIsNone(display.click_count_from_label("3"))
        self.assertIsNone(display.click_count_from_label("三次"))
        self.assertIsNone(display.click_count_from_label(None))
        self.assertIsNone(display.click_count_from_label(True))

    def test_result_labels(self):
        expected = {
            "OK": "成功",
            "SKIP": "跳过",
            "ABORTED": "已中止",
            "TIMEOUT": "超时",
            "TIMEOUT_CONTINUE": "超时后继续",
            "ERROR": "失败",
            "STOPPED": "已终止",
        }
        self.assertEqual(display.RESULT_LABELS, expected)
        for code, label in expected.items():
            self.assertEqual(display.result_label(code), label)
        self.assertEqual(display.result_label("UNKNOWN"), "UNKNOWN")


class TestKeyComboDisplay(unittest.TestCase):
    def test_modifiers_order_and_case(self):
        self.assertEqual(display.key_combo_display("ctrl+c"), "Ctrl+C")
        self.assertEqual(display.key_combo_display("shift+ctrl+alt+c"), "Ctrl+Alt+Shift+C")
        self.assertEqual(display.key_combo_display("win+shift+ctrl+alt+c"), "Ctrl+Alt+Shift+Win+C")
        self.assertEqual(display.key_combo_display("CTRL+C"), "Ctrl+C")
        self.assertEqual(display.key_combo_display("alt+tab"), "Alt+制表")

    def test_named_keys_and_function_keys(self):
        cases = {
            "enter": "回车",
            "tab": "制表",
            "esc": "Esc",
            "space": "空格",
            "backspace": "退格",
            "delete": "删除",
            "insert": "插入",
            "home": "行首",
            "end": "行尾",
            "pageup": "上翻页",
            "pagedown": "下翻页",
            "up": "上方向键",
            "down": "下方向键",
            "left": "左方向键",
            "right": "右方向键",
            "f1": "F1",
            "f9": "F9",
            "f12": "F12",
            "f24": "F24",
            "a": "A",
            "1": "1",
            "-": "-",
        }
        for raw, expected in cases.items():
            self.assertEqual(display.key_combo_display(raw), expected, raw)
        self.assertEqual(display.key_combo_display("ctrl+down"), "Ctrl+下方向键")
        self.assertEqual(display.key_combo_display("ctrl+shift+esc"), "Ctrl+Shift+Esc")

    def test_unknown_and_empty(self):
        self.assertEqual(display.key_combo_display(""), "")
        self.assertEqual(display.key_combo_display("   "), "   ")
        self.assertEqual(display.key_combo_display("ctrl+unknown"), "Ctrl+unknown")
        self.assertEqual(display.key_combo_display("a+b"), "A+B")


class TestFormatNumber(unittest.TestCase):
    def test_format_number(self):
        self.assertEqual(display.format_number(12), "12")
        self.assertEqual(display.format_number(12.0), "12")
        self.assertEqual(display.format_number(0.9), "0.9")
        self.assertEqual(display.format_number(1.25), "1.25")
        self.assertEqual(display.format_number(1.5000), "1.5")
        self.assertEqual(display.format_number("abc"), "abc")
        self.assertEqual(display.format_number(True), "True")
        self.assertEqual(display.format_number(False), "False")


class TestModifiersAndClock(unittest.TestCase):
    def test_modifiers_display(self):
        self.assertEqual(display.modifiers_display("ctrl"), "Ctrl")
        self.assertEqual(display.modifiers_display("ctrl+shift"), "Ctrl+Shift")
        self.assertEqual(display.modifiers_display("SHIFT+CTRL+alt"), "Shift+Ctrl+Alt")
        self.assertEqual(display.modifiers_display("control+windows"), "Ctrl+Win")
        self.assertEqual(display.modifiers_display(""), "")
        self.assertEqual(display.modifiers_display("   "), "")
        self.assertEqual(display.modifiers_display(None), "")
        self.assertEqual(display.modifiers_display(123), "")

    def test_format_clock(self):
        self.assertEqual(display.format_clock(0), "00:00")
        self.assertEqual(display.format_clock(5), "00:05")
        self.assertEqual(display.format_clock(59), "00:59")
        self.assertEqual(display.format_clock(60), "01:00")
        self.assertEqual(display.format_clock(125.9), "02:05")
        self.assertEqual(display.format_clock(3599), "59:59")
        self.assertEqual(display.format_clock(3600), "1:00:00")
        self.assertEqual(display.format_clock(3723), "1:02:03")
        self.assertEqual(display.format_clock(-5), "00:00")
        self.assertEqual(display.format_clock("abc"), "00:00")


class TestFormatStepLine(unittest.TestCase):
    def test_prefix_enabled_and_disabled(self):
        line = display.format_step_line(0, {"type": "mouse_move", "x": 10, "y": 20})
        self.assertEqual(line, "001 [启用] 鼠标移动 (10, 20)")
        line = display.format_step_line(
            4, {"type": "mouse_move", "x": 10, "y": 20, "enabled": False}
        )
        self.assertEqual(line, "005 [禁用] 鼠标移动 (10, 20)")

    def test_mouse_move(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "mouse_move", "x": 100, "y": 200}),
            "001 [启用] 鼠标移动 (100, 200)",
        )

    def test_click_variants(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "click", "x": 10, "y": 20}),
            "001 [启用] 左键单击 (10, 20)",
        )
        self.assertEqual(
            display.format_step_line(
                0, {"type": "click", "x": 10, "y": 20, "button": "right", "count": 2}
            ),
            "001 [启用] 右键双击 (10, 20)",
        )
        self.assertEqual(
            display.format_step_line(0, {"type": "click"}),
            "001 [启用] 左键单击（当前位置）",
        )
        self.assertEqual(
            display.format_step_line(
                0, {"type": "click", "button": "middle", "count": 2}
            ),
            "001 [启用] 中键双击（当前位置）",
        )
        self.assertEqual(
            display.format_step_line(
                0, {"type": "click", "x": 10, "y": 20, "modifiers": "ctrl"}
            ),
            "001 [启用] Ctrl+左键单击 (10, 20)",
        )
        self.assertEqual(
            display.format_step_line(
                0,
                {
                    "type": "click",
                    "x": 10,
                    "y": 20,
                    "button": "right",
                    "count": 2,
                    "modifiers": "ctrl+shift",
                },
            ),
            "001 [启用] Ctrl+Shift+右键双击 (10, 20)",
        )
        self.assertEqual(
            display.format_step_line(
                0, {"type": "click", "modifiers": "ctrl"}
            ),
            "001 [启用] Ctrl+左键单击（当前位置）",
        )

    def test_drag(self):
        self.assertEqual(
            display.format_step_line(
                0, {"type": "drag", "x": 1, "y": 2, "to_x": 30, "to_y": 40}
            ),
            "001 [启用] 拖拽 左键 (1, 2) → (30, 40)",
        )
        self.assertEqual(
            display.format_step_line(
                0,
                {
                    "type": "drag",
                    "x": 1,
                    "y": 2,
                    "to_x": 30,
                    "to_y": 40,
                    "button": "right",
                },
            ),
            "001 [启用] 拖拽 右键 (1, 2) → (30, 40)",
        )
        self.assertEqual(
            display.format_step_line(
                0,
                {
                    "type": "drag",
                    "x": 1,
                    "y": 2,
                    "to_x": 30,
                    "to_y": 40,
                    "modifiers": "ctrl",
                },
            ),
            "001 [启用] Ctrl+拖拽 左键 (1, 2) → (30, 40)",
        )

    def test_scroll(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "scroll", "dy": 3}),
            "001 [启用] 滚轮 向上 3 格",
        )
        self.assertEqual(
            display.format_step_line(0, {"type": "scroll", "dy": -2}),
            "001 [启用] 滚轮 向下 2 格",
        )
        self.assertEqual(
            display.format_step_line(0, {"type": "scroll", "dy": 0}),
            "001 [启用] 滚轮 0 格",
        )

    def test_key(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "key", "keys": "ctrl+c"}),
            "001 [启用] 按键 Ctrl+C",
        )
        self.assertEqual(
            display.format_step_line(0, {"type": "key", "keys": "down"}),
            "001 [启用] 按键 下方向键",
        )
        self.assertEqual(
            display.format_step_line(
                0, {"type": "key", "keys": "ctrl+c", "action": "down"}
            ),
            "001 [启用] 按键 Ctrl+C（按住）",
        )
        self.assertEqual(
            display.format_step_line(
                0, {"type": "key", "keys": "ctrl+c", "action": "up"}
            ),
            "001 [启用] 按键 Ctrl+C（松开）",
        )

    def test_text_truncation(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "text", "text": "你好"}),
            "001 [启用] 输入文本「你好」",
        )
        short_text = "123456789012345"
        self.assertEqual(
            display.format_step_line(0, {"type": "text", "text": short_text}),
            "001 [启用] 输入文本「%s」" % short_text,
        )
        long_text = "1234567890123456"
        self.assertEqual(
            display.format_step_line(0, {"type": "text", "text": long_text}),
            "001 [启用] 输入文本「123456789012345…」",
        )

    def test_sleep(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "sleep", "ms": 250}),
            "001 [启用] 固定等待 250 毫秒",
        )
        self.assertEqual(
            display.format_step_line(0, {"type": "sleep"}),
            "001 [启用] 固定等待 100 毫秒",
        )

    def test_wait_region(self):
        step = {
            "type": "wait_region",
            "region": {"x": 10, "y": 20, "w": 40, "h": 30},
            "mode": "match",
            "tolerance": 12,
            "min_match_ratio": 0.9,
        }
        self.assertEqual(
            display.format_step_line(0, step),
            "001 [启用] 等待区域 匹配基准 (10, 20, 40×30) 容差 12 最低比例 0.9",
        )
        step["mode"] = "not_match"
        step["tolerance"] = 0
        step["min_match_ratio"] = 1
        self.assertEqual(
            display.format_step_line(0, step),
            "001 [启用] 等待区域 等待消失 (10, 20, 40×30) 容差 0 最低比例 1",
        )

    def test_wait_conditions(self):
        step = {
            "type": "wait_conditions",
            "conditions": [
                {
                    "region": {"x": 10, "y": 20, "w": 40, "h": 30},
                    "mode": "match",
                },
                {
                    "region": {"x": 1, "y": 2, "w": 5, "h": 6},
                    "mode": "not_match",
                },
            ],
            "on_match": "continue",
            "target_flow": "",
        }
        self.assertEqual(
            display.format_step_line(0, step),
            "001 [启用] 多条件等待 2 项 [匹配基准 (10, 20, 40×30)、等待消失 (1, 2, 5×6)] → 继续本工作流",
        )
        step["on_match"] = "call_flow"
        step["target_flow"] = "C:\\flows\\b.macro.json"
        self.assertEqual(
            display.format_step_line(0, step),
            "001 [启用] 多条件等待 2 项 [匹配基准 (10, 20, 40×30)、等待消失 (1, 2, 5×6)] → 调用动作流 C:\\flows\\b.macro.json",
        )
        step["target_flow"] = "  "
        self.assertTrue(display.format_step_line(0, step).endswith("→ 调用动作流 （未设置）"))
        self.assertEqual(
            display.format_step_line(0, {"type": "wait_conditions"}),
            "001 [启用] 多条件等待 0 项 [] → 继续本工作流",
        )

    def test_stop_playback(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "stop_playback"}),
            "001 [启用] 终止回放",
        )

    def test_unknown_type(self):
        self.assertEqual(
            display.format_step_line(0, {"type": "mystery"}),
            "001 [启用] 未知步骤（mystery）",
        )

    def test_comment_and_long_delay(self):
        line = display.format_step_line(
            0, {"type": "sleep", "ms": 100, "comment": "等页面加载"}
        )
        self.assertEqual(line, "001 [启用] 固定等待 100 毫秒  注释：等页面加载")
        line = display.format_step_line(
            0, {"type": "click", "x": 1, "y": 2, "delay_ms": 1500}
        )
        self.assertEqual(line, "001 [启用] 左键单击 (1, 2)  [长等待 1500 毫秒]")
        line = display.format_step_line(
            0, {"type": "click", "x": 1, "y": 2, "delay_ms": 1000}
        )
        self.assertNotIn("长等待", line)
        line = display.format_step_line(
            1,
            {
                "type": "click",
                "x": 1,
                "y": 2,
                "delay_ms": 1200.5,
                "comment": "慢",
                "enabled": False,
            },
        )
        self.assertEqual(
            line, "002 [禁用] 左键单击 (1, 2)  注释：慢  [长等待 1200.5 毫秒]"
        )


class TestFormatStepCells(unittest.TestCase):
    def test_all_step_types(self):
        cases = [
            (
                {"type": "mouse_move", "x": 10, "y": 20},
                "鼠标移动",
                "鼠标移动 (10, 20)",
            ),
            ({"type": "click", "x": 10, "y": 20}, "点击", "左键单击 (10, 20)"),
            (
                {"type": "drag", "x": 1, "y": 2, "to_x": 30, "to_y": 40},
                "拖拽",
                "拖拽 左键 (1, 2) → (30, 40)",
            ),
            ({"type": "scroll", "dy": -2}, "滚轮", "滚轮 向下 2 格"),
            ({"type": "key", "keys": "ctrl+c"}, "按键", "按键 Ctrl+C"),
            ({"type": "text", "text": "你好"}, "输入文本", "输入文本「你好」"),
            ({"type": "sleep", "ms": 250}, "固定等待", "固定等待 250 毫秒"),
            (
                {
                    "type": "wait_region",
                    "region": {"x": 10, "y": 20, "w": 40, "h": 30},
                    "mode": "match",
                    "tolerance": 12,
                    "min_match_ratio": 0.9,
                },
                "等待区域",
                "等待区域 匹配基准 (10, 20, 40×30) 容差 12 最低比例 0.9",
            ),
            (
                {
                    "type": "wait_conditions",
                    "conditions": [
                        {
                            "region": {"x": 10, "y": 20, "w": 40, "h": 30},
                            "mode": "match",
                        }
                    ],
                    "on_match": "continue",
                },
                "多条件等待",
                "多条件等待 1 项 [匹配基准 (10, 20, 40×30)] → 继续本工作流",
            ),
            ({"type": "stop_playback"}, "终止回放", "终止回放"),
        ]
        for index0, (step, type_label, summary) in enumerate(cases):
            cells = display.format_step_cells(index0, step)
            self.assertEqual(
                sorted(cells), ["delay_ms", "enabled", "index", "summary", "type"]
            )
            self.assertEqual(cells["index"], "%03d" % (index0 + 1))
            self.assertIs(cells["enabled"], True)
            self.assertEqual(cells["type"], type_label)
            self.assertEqual(cells["summary"], summary)
            self.assertEqual(cells["delay_ms"], 0.0)

    def test_click_at_current_position(self):
        cells = display.format_step_cells(0, {"type": "click"})
        self.assertEqual(cells["type"], "点击")
        self.assertEqual(cells["summary"], "左键单击（当前位置）")

    def test_comment_long_delay_and_disabled(self):
        cells = display.format_step_cells(
            1,
            {
                "type": "click",
                "x": 1,
                "y": 2,
                "delay_ms": 1200.5,
                "comment": "慢",
                "enabled": False,
            },
        )
        self.assertEqual(cells["index"], "002")
        self.assertIs(cells["enabled"], False)
        self.assertEqual(cells["type"], "点击")
        self.assertEqual(
            cells["summary"], "左键单击 (1, 2)  注释：慢  [长等待 1200.5 毫秒]"
        )
        self.assertEqual(cells["delay_ms"], 1200.5)

    def test_delay_boundary_and_invalid(self):
        cells = display.format_step_cells(
            0, {"type": "sleep", "ms": 1, "delay_ms": 1000}
        )
        self.assertEqual(cells["delay_ms"], 1000.0)
        self.assertNotIn("长等待", cells["summary"])
        cells = display.format_step_cells(
            0, {"type": "sleep", "ms": 1, "delay_ms": "abc"}
        )
        self.assertEqual(cells["delay_ms"], 0.0)

    def test_unknown_type(self):
        cells = display.format_step_cells(0, {"type": "mystery"})
        self.assertEqual(cells["type"], "mystery")
        self.assertEqual(cells["summary"], "未知步骤（mystery）")

    def test_line_is_assembled_from_cells(self):
        step = {
            "type": "key",
            "keys": "ctrl+c",
            "action": "down",
            "comment": "c",
            "enabled": False,
        }
        cells = display.format_step_cells(4, step)
        self.assertEqual(
            display.format_step_line(4, step),
            "%s [%s] %s" % (cells["index"], "禁用", cells["summary"]),
        )


if __name__ == "__main__":
    unittest.main()
