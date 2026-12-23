# -*- coding: utf-8 -*-
"""ui.py 编辑窗口（EditorWindow）与 pick_region 的测试（Wine + Xvfb）。"""
import copy
import json
import os
import re
import shutil
import sys
import tempfile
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
import display  # noqa: E402
import player  # noqa: E402
import ui  # noqa: E402
import vision  # noqa: E402
import winapi  # noqa: E402


def pump(root, seconds=0.2, predicate=None, timeout=None):
    duration = timeout if timeout is not None else seconds
    deadline = time.time() + duration
    while True:
        try:
            root.update()
        except Exception:
            break
        if predicate is not None and predicate():
            return True
        if time.time() >= deadline:
            break
        time.sleep(0.01)
    if predicate is not None:
        try:
            root.update()
        except Exception:
            pass
        return bool(predicate())
    return True


def make_flow(steps, name="editor_test", settings=None, screen=None):
    flow = model.new_flow(name, screen or winapi.get_screen_size())
    flow["settings"] = dict(settings) if settings is not None else dict(model.DEFAULT_SETTINGS)
    flow["steps"] = copy.deepcopy(steps)
    return flow


class EditorTestBase(unittest.TestCase):
    def setUp(self):
        winapi.set_dpi_aware()
        self.temp_dir = tempfile.mkdtemp(prefix="macro_ui_editor_")
        self.config_path = os.path.join(self.temp_dir, "macro.ini")
        self.log_path = os.path.join(self.temp_dir, "macro.log")
        model.save_config({}, self.config_path)
        # 默认关闭倒计时：既有用例验证的是"受理后立即开播"路径
        config = model.load_config(self.config_path)
        config["playback"]["countdown_ms"] = "0"
        model.save_config(config, self.config_path)
        self.app = ui.MacroApp(
            config_path=self.config_path,
            log_path=self.log_path,
            start_hotkeys=False,
        )
        self.app.root.update()

    def tearDown(self):
        try:
            self.app.close()
        except Exception:
            pass
        time.sleep(0.05)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def open_with_flow(self, flow):
        self.app.flow = copy.deepcopy(flow)
        editor = self.app.open_editor()
        self.assertIsNotNone(editor)
        self.app.root.update()
        return editor

    @staticmethod
    def row_values(editor, index):
        return tuple(editor.tree.item(str(index), "values"))

    @staticmethod
    def row_tags(editor, index):
        return tuple(editor.tree.item(str(index), "tags"))

    def row_summary(self, editor, index):
        return self.row_values(editor, index)[2]

    # ---------- 1. 打开/取消/确定 ----------
    def test_open_confirm_cancel(self):
        app = self.app
        self.assertIsNone(app.flow)
        editor = app.open_editor()
        self.assertIsNotNone(editor)
        self.assertIsInstance(editor, ui.EditorWindow)
        self.assertIs(app.editor, editor)
        self.assertEqual(editor.new_type_var.get(), "点击")
        self.assertEqual(
            tuple(editor.new_type_combo.cget("values")),
            (
                "鼠标移动",
                "点击",
                "拖拽",
                "滚轮",
                "按键",
                "输入文本",
                "固定等待",
                "等待区域",
                "多条件等待",
                "终止回放",
            ),
        )
        self.assertIsNotNone(app.flow)
        self.assertEqual(app.flow["steps"], [])
        self.assertEqual(model.validate_flow(app.flow), [])
        self.assertEqual(app.flow["settings"], model.DEFAULT_SETTINGS)
        app.root.update()
        self.assertEqual(str(editor.grab_current()), str(editor))
        editor.cancel()
        app.root.update()
        self.assertIsNone(app.editor)
        # 打开前无动作流：取消后恢复为无动作流
        self.assertIsNone(app.flow)
        self.assertIsNone(app.flow_path)

        flow = make_flow(
            [
                {"type": "sleep", "ms": 100},
                {"type": "click", "x": 10, "y": 20},
                {"type": "text", "text": "abc"},
            ]
        )
        app.flow = copy.deepcopy(flow)
        editor = app.open_editor()
        self.assertEqual(len(editor.steps), 3)
        self.assertEqual(editor.selected_index, -1)
        self.assertEqual(editor.header_var.get(), "请选择左侧步骤")
        self.assertEqual(len(editor.tree.get_children()), 3)
        self.assertEqual(editor.tree.get_children(), ("0", "1", "2"))

        editor.select_step(0)
        self.assertEqual(editor.selected_index, 0)
        self.assertIn("第 1 步：固定等待", editor.header_var.get())
        editor.field_vars["ms"].set("321")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["ms"], 321)
        self.assertEqual(editor.selected_index, 0)
        editor.confirm()
        app.root.update()
        self.assertIsNone(app.editor)
        self.assertEqual(app.flow["steps"][0]["ms"], 321)
        self.assertIn("编辑已应用", app.status_var.get())

        # 再次打开，修改后取消 → app.flow 保持之前内容
        editor = app.open_editor()
        editor.select_step(0)
        editor.field_vars["ms"].set("999")
        editor.cancel()
        app.root.update()
        self.assertIsNone(app.editor)
        self.assertEqual(app.flow["steps"][0]["ms"], 321)

    # ---------- 1b. Treeview 列定义与行内容 ----------
    def test_tree_columns_values_and_tags(self):
        from tkinter import ttk

        flow = make_flow(
            [
                {"type": "sleep", "ms": 100},
                {"type": "click", "x": 10, "y": 20, "delay_ms": 1500, "comment": "慢"},
                {"type": "text", "text": "abc", "enabled": False},
            ]
        )
        editor = self.open_with_flow(flow)
        self.assertIsInstance(editor.tree, ttk.Treeview)
        self.assertFalse(hasattr(editor, "listbox"))
        self.assertEqual(
            tuple(editor.tree.cget("columns")),
            ("index", "type", "summary", "delay", "enabled"),
        )
        self.assertEqual(
            tuple(str(value) for value in editor.tree.cget("show")), ("headings",)
        )
        self.assertEqual(str(editor.tree.cget("selectmode")), "extended")
        self.assertEqual(
            [
                editor.tree.heading(column, "text")
                for column in editor.tree.cget("columns")
            ],
            ["序号", "类型", "摘要", "延时", "启用"],
        )
        self.assertEqual(
            self.row_values(editor, 0),
            ("001", "固定等待", "固定等待 100 毫秒", "0", "✓"),
        )
        self.assertEqual(
            self.row_values(editor, 1),
            (
                "002",
                "点击",
                "左键单击 (10, 20)  注释：慢  [长等待 1500 毫秒]",
                "1500",
                "✓",
            ),
        )
        self.assertEqual(
            self.row_values(editor, 2),
            ("003", "输入文本", "输入文本「abc」", "0", "✗"),
        )
        self.assertEqual(self.row_tags(editor, 0), ())
        self.assertEqual(self.row_tags(editor, 1), ("zebra", "long_delay"))
        self.assertEqual(self.row_tags(editor, 2), ("disabled",))
        # 标签配色取自当前主题调色板
        light = ui.theme.palette("light")
        self.assertEqual(
            str(editor.tree.tag_configure("zebra", "background")), light["row_odd"]
        )
        self.assertEqual(
            str(editor.tree.tag_configure("long_delay", "background")),
            light["row_long_delay"],
        )
        self.assertEqual(
            str(editor.tree.tag_configure("disabled", "foreground")),
            light["row_disabled_text"],
        )
        # _format_step 仍是 v0.2 的整行文本
        self.assertEqual(
            editor._format_step(1, editor.steps[1]),
            display.format_step_line(1, editor.steps[1]),
        )
        self.assertEqual(
            editor._format_step(1, editor.steps[1]),
            "002 [启用] 左键单击 (10, 20)  注释：慢  [长等待 1500 毫秒]",
        )

    def test_tree_columns_scale_with_font_scale(self):
        editor = self.open_with_flow(make_flow([{"type": "sleep", "ms": 10}]))
        self.assertEqual(int(editor.tree.column("type", "width")), 76)
        self.assertEqual(int(editor.tree.column("summary", "minwidth")), 220)
        self.app.config["ui"]["font_scale"] = "1.5"
        editor.refresh_list()
        self.assertEqual(int(editor.tree.column("type", "width")), 114)
        self.assertEqual(int(editor.tree.column("summary", "minwidth")), 330)
        self.app.config["ui"]["font_scale"] = "1.0"
        editor.refresh_list()
        self.assertEqual(int(editor.tree.column("type", "width")), 76)

    def test_editor_window_grows_to_fit_tall_form(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 10},
                {
                    "type": "wait_region",
                    "region": {"x": 0, "y": 0, "w": 40, "h": 40},
                    "mode": "match",
                    "baseline": [["#2F6FEB"] * 5 for _ in range(5)],
                    "tolerance": 12,
                    "min_match_ratio": 0.9,
                },
            ]
        )
        editor = self.open_with_flow(flow)
        base_width, base_height = [
            int(value) for value in editor.geometry().split("+")[0].split("x")
        ]
        self.assertGreaterEqual(base_width, 900)
        self.assertGreaterEqual(base_height, 600)
        editor.select_step(1)
        editor.update_idletasks()
        width, height = [
            int(value) for value in editor.geometry().split("+")[0].split("x")
        ]
        # 表单内容所需高度不超过窗口，不会被裁切
        self.assertGreaterEqual(height, int(editor.right_frame.winfo_reqheight()))
        self.assertGreaterEqual(width, base_width)
        self.assertGreaterEqual(height, base_height)
        # 只放大不缩小：换成短表单后窗口保持原尺寸
        editor.select_step(0)
        self.assertEqual(
            [int(value) for value in editor.geometry().split("+")[0].split("x")],
            [width, height],
        )

    def test_tree_selection_drives_form(self):
        editor = self.open_with_flow(
            make_flow(
                [
                    {"type": "sleep", "ms": 100},
                    {"type": "click", "x": 10, "y": 20},
                ]
            )
        )
        self.assertEqual(editor.tree.selection(), ())
        editor.tree.selection_set("1")
        self.app.root.update()
        self.assertEqual(editor.selected_index, 1)
        self.assertIn("第 2 步：点击", editor.header_var.get())
        self.assertEqual(editor.field_vars["x"].get(), "10")

        # 越界选中：清空表单与选中
        editor.select_step(9)
        self.assertEqual(editor.selected_index, -1)
        self.assertEqual(editor.tree.selection(), ())
        self.assertEqual(editor.header_var.get(), "请选择左侧步骤")

        editor.select_step(0)
        self.assertEqual(editor.tree.selection(), ("0",))
        self.assertEqual(editor.tree.focus(), "0")
        self.assertIn("第 1 步：固定等待", editor.header_var.get())

    # ---------- 2. 增删改移/复制/禁用/校验 ----------
    def test_add_invalid_and_confirm_keeps_window(self):
        editor = self.open_with_flow(make_flow([{"type": "sleep", "ms": 10}]))
        editor.add_step("sleep")
        self.assertEqual(len(editor.steps), 2)
        self.assertEqual(editor.selected_index, 1)
        editor.field_vars["ms"].set("250")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[1]["ms"], 250)

        editor.field_vars["ms"].set("abc")
        before = copy.deepcopy(editor.steps[1])
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(editor.apply_form())
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "字段错误")
        self.assertEqual(editor.steps[1], before)

        # confirm 时表单非法不关窗
        with mock.patch("ui.messagebox.showerror") as showerror:
            editor.confirm()
            showerror.assert_called_once()
        self.assertIs(self.app.editor, editor)
        editor.field_vars["ms"].set("300")
        editor.cancel()

    def test_switch_types_all_valid(self):
        editor = self.open_with_flow(make_flow([]))
        cases = [
            ("mouse_move", {"x": "111", "y": "222"}),
            ("click", {"x": "33", "y": "44"}),
            ("drag", {"x": "1", "y": "2", "to_x": "3", "to_y": "4", "duration_ms": "450"}),
            ("scroll", {"dy": "-3"}),
            ("key", {"keys": "ctrl+c", "action": "按住"}),
            ("text", {"text": "中文输入"}),
            ("sleep", {"ms": "150"}),
        ]
        for step_type, values in cases:
            editor.new_type_var.set(display.step_type_label(step_type))
            editor.add_step()
            selected = editor.selected_index
            self.assertEqual(editor.steps[selected]["type"], step_type)
            self.assertIn(
                "第 %d 步：%s" % (selected + 1, display.step_type_label(step_type)),
                editor.header_var.get(),
            )
            for name, value in values.items():
                self.assertIn(name, editor.field_vars, "%s 缺少字段 %s" % (step_type, name))
                editor.field_vars[name].set(value)
            self.assertTrue(editor.apply_form(), "%s 表单应用失败" % step_type)
            step = editor.steps[editor.selected_index]
            self.assertEqual(step["type"], step_type)
            self.assertEqual(model.validate_step(step, editor.selected_index), [])
            if step_type == "mouse_move":
                self.assertEqual((step["x"], step["y"]), (111, 222))
            elif step_type == "click":
                self.assertEqual((step["x"], step["y"]), (33, 44))
                self.assertEqual(step["button"], "left")
                self.assertEqual(step["count"], 1)
            elif step_type == "drag":
                self.assertEqual(step["duration_ms"], 450)
                self.assertEqual((step["to_x"], step["to_y"]), (3, 4))
                self.assertEqual(step["button"], "left")
            elif step_type == "scroll":
                self.assertEqual(step["dy"], -3)
            elif step_type == "key":
                self.assertEqual(step["keys"], "ctrl+c")
                self.assertEqual(step["action"], "down")
            elif step_type == "text":
                self.assertEqual(step["text"], "中文输入")
            elif step_type == "sleep":
                self.assertEqual(step["ms"], 150)

        # click 勾选"当前位置"时省略 x、y
        click_index = None
        for index, step in enumerate(editor.steps):
            if step.get("type") == "click":
                click_index = index
                break
        self.assertIsNotNone(click_index)
        editor.select_step(click_index)
        editor.click_current_var.set(True)
        editor._update_click_current_state()
        self.assertEqual(
            str(editor._click_coord_entries[0]["state"]), "disabled"
        )
        self.assertTrue(editor.apply_form())
        click_step = editor.steps[editor.selected_index]
        self.assertEqual(click_step["type"], "click")
        self.assertNotIn("x", click_step)
        self.assertNotIn("y", click_step)
        self.assertEqual(model.validate_step(click_step, editor.selected_index), [])
        self.assertIn("当前位置", self.row_summary(editor, editor.selected_index))

        flow_errors = model.validate_flow(editor.flow)
        self.assertEqual(flow_errors, [])

    def test_duplicate_delete_move_toggle(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 10},
                {"type": "scroll", "dy": 2},
                {"type": "text", "text": "x"},
            ]
        )
        editor = self.open_with_flow(flow)

        editor.select_step(0)
        editor.duplicate_selected()
        self.assertEqual(len(editor.steps), 4)
        self.assertEqual(editor.selected_index, 1)
        original = editor.steps[0]
        duplicate = editor.steps[1]
        self.assertEqual(original, duplicate)
        self.assertIsNot(original, duplicate)
        self.assertEqual(editor.steps[2]["type"], "scroll")

        editor.delete_selected()
        self.assertEqual(len(editor.steps), 3)
        self.assertEqual(editor.selected_index, 1)
        self.assertEqual(editor.steps[1]["type"], "scroll")
        self.assertEqual(
            [step["type"] for step in editor.steps], ["sleep", "scroll", "text"]
        )

        editor.select_step(1)
        editor.move_selected(-1)
        self.assertEqual(editor.selected_index, 0)
        self.assertEqual(
            [step["type"] for step in editor.steps], ["scroll", "sleep", "text"]
        )
        editor.move_selected(1)
        self.assertEqual(editor.selected_index, 1)
        self.assertEqual(
            [step["type"] for step in editor.steps], ["sleep", "scroll", "text"]
        )
        # 越界忽略
        editor.move_selected(-5)
        self.assertEqual(editor.selected_index, 1)
        self.assertEqual(
            [step["type"] for step in editor.steps], ["sleep", "scroll", "text"]
        )

        editor.toggle_enabled()
        self.assertIs(editor.steps[1]["enabled"], False)
        self.assertEqual(editor.selected_index, 1)
        self.assertIn("disabled", self.row_tags(editor, 1))
        self.assertEqual(self.row_values(editor, 1)[4], "✗")
        editor.toggle_enabled()
        self.assertNotIn("enabled", editor.steps[1])
        self.assertNotIn("disabled", self.row_tags(editor, 1))
        self.assertEqual(self.row_values(editor, 1)[4], "✓")

        # 删除到空列表
        editor.select_step(0)
        editor.delete_selected()
        editor.select_step(0)
        editor.delete_selected()
        editor.select_step(0)
        editor.delete_selected()
        self.assertEqual(editor.steps, [])
        self.assertEqual(editor.selected_index, -1)
        self.assertEqual(editor.header_var.get(), "请选择左侧步骤")

    # ---------- 3. 长延时标黄与一键转换 ----------
    def test_long_delay_highlight_and_convert(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 10},
                {"type": "click", "x": 100, "y": 100, "delay_ms": 1500},
            ]
        )
        editor = self.open_with_flow(flow)
        self.assertEqual(len(editor.tree.get_children()), 2)
        editor.select_step(1)
        self.assertIn("[长等待 1500 毫秒]", self.row_summary(editor, 1))
        self.assertIn("左键单击 (100, 100)", self.row_summary(editor, 1))
        self.assertIn("固定等待 10 毫秒", self.row_summary(editor, 0))
        self.assertIn("long_delay", self.row_tags(editor, 1))
        self.assertNotIn("long_delay", self.row_tags(editor, 0))
        self.assertNotEqual(str(editor.convert_button["state"]), "disabled")
        editor.select_step(0)
        self.assertEqual(str(editor.convert_button["state"]), "disabled")
        editor.select_step(1)
        self.assertNotEqual(str(editor.convert_button["state"]), "disabled")

        baseline = [["#2F6FEB"] * 5 for _ in range(5)]
        with mock.patch(
            "ui.pick_region",
            return_value=({"x": 100, "y": 100, "w": 40, "h": 40}, baseline),
        ) as pick:
            editor.convert_long_delay_to_wait()
            pick.assert_called_once()
        self.assertEqual(len(editor.steps), 3)
        self.assertEqual(editor.selected_index, 1)
        wait_step = editor.steps[1]
        click_step = editor.steps[2]
        self.assertEqual(wait_step["type"], "wait_region")
        self.assertEqual(wait_step["mode"], "match")
        self.assertEqual(wait_step["region"], {"x": 100, "y": 100, "w": 40, "h": 40})
        self.assertEqual(wait_step["baseline"], baseline)
        for key in ("tolerance", "min_match_ratio", "stable_hits", "poll_ms", "timeout_ms", "on_timeout"):
            self.assertEqual(wait_step[key], model.WAIT_DEFAULTS[key])
        self.assertEqual(click_step["type"], "click")
        self.assertEqual(click_step["x"], 100)
        self.assertEqual(model.get_delay_ms(click_step), 0)
        self.assertEqual(model.validate_flow(editor.flow), [])
        self.assertNotIn("long_delay", self.row_tags(editor, 2))

    def test_convert_cancel_keeps_steps(self):
        flow = make_flow([{"type": "click", "x": 50, "y": 60, "delay_ms": 1200}])
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        with mock.patch("ui.pick_region", return_value=None):
            editor.convert_long_delay_to_wait()
        self.assertEqual(len(editor.steps), 1)
        self.assertEqual(editor.steps[0]["delay_ms"], 1200)
        self.assertEqual(editor.selected_index, 0)

    # ---------- 4. 新增等待区域 ----------
    def test_add_wait_region(self):
        editor = self.open_with_flow(make_flow([]))
        editor.new_type_var.set("等待区域")
        baseline = [["#2F6FEB"] * 5 for _ in range(5)]
        with mock.patch(
            "ui.pick_region",
            return_value=({"x": 200, "y": 120, "w": 50, "h": 30}, baseline),
        ) as pick:
            editor.add_step()
            pick.assert_called_once()
            self.assertEqual(pick.call_args[0][0], self.app.root)
        self.assertEqual(len(editor.steps), 1)
        step = editor.steps[0]
        self.assertEqual(editor.selected_index, 0)
        self.assertEqual(step["type"], "wait_region")
        self.assertEqual(step["mode"], "match")
        self.assertEqual(step["region"], {"x": 200, "y": 120, "w": 50, "h": 30})
        self.assertEqual(step["baseline"], baseline)
        self.assertEqual(model.validate_step(step, 0), [])
        self.assertIn("基准颜色：已采集", editor._baseline_label_var.get())
        self.assertIn(
            "等待区域 匹配基准 (200, 120, 50×30) 容差 12 最低比例 0.9",
            self.row_summary(editor, 0),
        )
        self.assertEqual(len(editor.tree.get_children()), 1)

        with mock.patch("ui.pick_region", return_value=None):
            editor.add_step()
        self.assertEqual(len(editor.steps), 1)

    def test_add_step_accepts_english_and_chinese_names(self):
        editor = self.open_with_flow(make_flow([]))
        editor.add_step("固定等待")
        self.assertEqual(editor.steps[0]["type"], "sleep")
        editor.add_step("sleep")
        self.assertEqual(editor.steps[1]["type"], "sleep")
        editor.add_step("click")
        self.assertEqual(editor.steps[2]["type"], "click")
        editor.add_step("未知")
        self.assertEqual(len(editor.steps), 3)

    def test_form_combo_chinese_labels_and_roundtrip(self):
        flow = make_flow(
            [
                {"type": "click", "x": 1, "y": 2, "button": "right", "count": 2},
                {
                    "type": "drag",
                    "x": 0,
                    "y": 0,
                    "to_x": 5,
                    "to_y": 5,
                    "button": "middle",
                    "duration_ms": 100,
                },
                {"type": "key", "keys": "ctrl+c", "action": "up"},
                {
                    "type": "wait_region",
                    "region": {"x": 0, "y": 0, "w": 40, "h": 40},
                    "mode": "not_match",
                    "baseline": [["#2F6FEB"] * 5 for _ in range(5)],
                    "tolerance": 12,
                    "min_match_ratio": 0.9,
                    "stable_hits": 2,
                    "poll_ms": 100,
                    "timeout_ms": 30000,
                    "on_timeout": "continue",
                },
            ]
        )
        editor = self.open_with_flow(flow)

        editor.select_step(0)
        self.assertEqual(editor.field_vars["button"].get(), "右键")
        self.assertEqual(editor.field_vars["count"].get(), "双击")
        editor.field_vars["button"].set("左键")
        editor.field_vars["count"].set("单击")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["button"], "left")
        self.assertEqual(editor.steps[0]["count"], 1)

        editor.select_step(1)
        self.assertEqual(editor.field_vars["button"].get(), "中键")
        editor.field_vars["button"].set("右键")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[1]["button"], "right")

        editor.select_step(2)
        self.assertEqual(editor.field_vars["action"].get(), "松开")
        editor.field_vars["action"].set("按下")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[2]["action"], "press")
        editor.field_vars["action"].set("按住")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[2]["action"], "down")

        editor.select_step(3)
        self.assertEqual(editor.field_vars["mode"].get(), "等待消失")
        self.assertEqual(editor.field_vars["on_timeout"].get(), "超时后继续")
        editor.field_vars["mode"].set("匹配基准")
        editor.field_vars["on_timeout"].set("超时后停止")
        self.assertTrue(editor.apply_form())
        step = editor.steps[3]
        self.assertEqual(step["mode"], "match")
        self.assertEqual(step["on_timeout"], "fail")
        self.assertEqual(model.validate_step(step, 3), [])

        # 列表行显示中文摘要，JSON 仍写规范英文值
        self.assertIn("左键单击 (1, 2)", self.row_summary(editor, 0))
        self.assertIn("拖拽 右键 (0, 0) → (5, 5)", self.row_summary(editor, 1))
        self.assertIn("按键 Ctrl+C", self.row_summary(editor, 2))
        self.assertIn(
            "等待区域 匹配基准 (0, 0, 40×40) 容差 12 最低比例 0.9",
            self.row_summary(editor, 3),
        )
        self.assertEqual(editor.steps[2]["action"], "down")
        self.assertEqual(editor.steps[1]["button"], "right")

    def test_unknown_combo_values_fall_back_to_defaults(self):
        flow = make_flow(
            [
                {
                    "type": "click",
                    "x": 1,
                    "y": 2,
                    "button": "top",
                    "count": 9,
                },
                {
                    "type": "key",
                    "keys": "ctrl+c",
                    "action": "tap",
                },
                {
                    "type": "wait_region",
                    "region": {"x": 0, "y": 0, "w": 40, "h": 40},
                    "mode": "other",
                    "baseline": [["#2F6FEB"] * 5 for _ in range(5)],
                    "on_timeout": "ignore",
                },
            ]
        )
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        self.assertEqual(editor.field_vars["button"].get(), "左键")
        self.assertEqual(editor.field_vars["count"].get(), "单击")
        self.assertEqual(editor.header_var.get(), "第 1 步：点击")
        with mock.patch("ui.messagebox.showerror") as showerror:
            editor.field_vars["button"].set("不存在")
            self.assertFalse(editor.apply_form())
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "字段错误")
            self.assertIn("鼠标按键 不是有效选项", showerror.call_args[0][1])
        editor.field_vars["button"].set("左键")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["button"], "left")
        self.assertEqual(editor.steps[0]["count"], 1)

        editor.select_step(1)
        self.assertEqual(editor.field_vars["action"].get(), "按下")
        editor.select_step(2)
        self.assertEqual(editor.field_vars["mode"].get(), "匹配基准")
        self.assertEqual(editor.field_vars["on_timeout"].get(), "超时后停止")

    # ---------- 5. 测试按钮 ----------
    def test_wait_region_test_button(self):
        import tkinter as tk

        app = self.app
        editor = self.open_with_flow(make_flow([]))
        window = tk.Toplevel(app.root)
        try:
            window.configure(bg="#2F6FEB")
            window.geometry("120x100+500+350")
            window.attributes("-topmost", True)
            window.update()
            time.sleep(0.25)
            app.root.update()
            region = {
                "x": int(window.winfo_rootx()) + 30,
                "y": int(window.winfo_rooty()) + 30,
                "w": 60,
                "h": 40,
            }
            baseline = [["#2F6FEB"] * 5 for _ in range(5)]
            step = model.make_wait_region_step(region, baseline, "match")
            step["poll_ms"] = 50
            editor.steps.clear()
            editor.steps.append(step)
            editor.flow["steps"] = editor.steps
            editor.refresh_list(select_index=0)
            editor.select_step(0)
            self.assertTrue(editor.apply_form())
            editor.start_or_stop_test()
            pump(app.root, 0.35)
            result = editor.test_result_var.get()
            self.assertIn("匹配 25/25", result)
            self.assertIn("100.0%", result)
            self.assertIn("匹配基准", result)
            self.assertEqual(
                editor.test_canvas.itemcget(editor._test_cells[0], "fill").lower(),
                "#3cb371",
            )

            window.configure(bg="#FF0000")
            window.update()
            pump(app.root, 0.4)
            result = editor.test_result_var.get()
            match = re.search(r"匹配 (\d+)/25", result)
            self.assertIsNotNone(match, "测试结果格式异常：%s" % result)
            self.assertLess(int(match.group(1)), 25, result)
            self.assertNotIn("100.0%", result)
            self.assertEqual(
                editor.test_canvas.itemcget(editor._test_cells[0], "fill").lower(),
                "#dc143c",
            )

            editor.start_or_stop_test()
            frozen = editor.test_result_var.get()
            self.assertEqual(editor.test_button.cget("text"), "测试")
            window.configure(bg="#00FF00")
            window.update()
            pump(app.root, 0.3)
            self.assertEqual(editor.test_result_var.get(), frozen)
        finally:
            try:
                window.destroy()
            except Exception:
                pass

    # ---------- 6. 拾取坐标 ----------
    def test_pick_coordinate(self):
        editor = self.open_with_flow(
            make_flow(
                [
                    {"type": "mouse_move", "x": 1, "y": 2},
                    {"type": "click", "x": 5, "y": 6},
                    {"type": "drag", "x": 10, "y": 20, "to_x": 30, "to_y": 40},
                ]
            )
        )
        editor.select_step(0)
        hidden_states = []

        def fake_pick_point(root_widget):
            hidden_states.append(editor.state())
            return (777, 555)

        with mock.patch("ui.pick_point", side_effect=fake_pick_point) as pick:
            editor.pick_coordinate("x")
            pump(self.app.root, 0.2)
            pick.assert_called_once()
            self.assertEqual(pick.call_args[0][0], self.app.root)
        self.assertEqual(hidden_states, ["withdrawn"])
        self.assertEqual(editor.state(), "normal")
        self.assertEqual(editor.field_vars["x"].get(), "777")
        self.assertEqual(editor.field_vars["y"].get(), "555")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["x"], 777)
        self.assertEqual(editor.steps[0]["y"], 555)

        # click 勾选当前位置后再拾取：取消勾选并回填 x、y
        editor.select_step(1)
        self.assertFalse(editor.click_current_var.get())
        editor.click_current_var.set(True)
        editor._update_click_current_state()
        with mock.patch("ui.pick_point", return_value=(111, 222)):
            editor.pick_coordinate()
        self.assertEqual(editor.state(), "normal")
        self.assertFalse(editor.click_current_var.get())
        self.assertEqual(editor.field_vars["x"].get(), "111")
        self.assertEqual(editor.field_vars["y"].get(), "222")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[1]["x"], 111)
        self.assertEqual(editor.steps[1]["y"], 222)

        # drag 终点回填 to_x/to_y，起点回填 x/y
        editor.select_step(2)
        with mock.patch("ui.pick_point", return_value=(333, 444)):
            editor.pick_coordinate("end")
        self.assertEqual(editor.state(), "normal")
        self.assertEqual(editor.field_vars["x"].get(), "10")
        self.assertEqual(editor.field_vars["y"].get(), "20")
        self.assertEqual(editor.field_vars["to_x"].get(), "333")
        self.assertEqual(editor.field_vars["to_y"].get(), "444")
        with mock.patch("ui.pick_point", return_value=(555, 666)):
            editor.pick_coordinate("start")
        self.assertEqual(editor.field_vars["x"].get(), "555")
        self.assertEqual(editor.field_vars["y"].get(), "666")
        self.assertEqual(editor.field_vars["to_x"].get(), "333")
        self.assertEqual(editor.field_vars["to_y"].get(), "444")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[2]["x"], 555)
        self.assertEqual(editor.steps[2]["y"], 666)
        self.assertEqual(editor.steps[2]["to_x"], 333)
        self.assertEqual(editor.steps[2]["to_y"], 444)

        # 取消：不改字段，窗口恢复
        editor.select_step(0)
        before_x = editor.field_vars["x"].get()
        before_y = editor.field_vars["y"].get()
        with mock.patch("ui.pick_point", return_value=None):
            editor.pick_coordinate("x")
        self.assertEqual(editor.state(), "normal")
        self.assertEqual(editor.field_vars["x"].get(), before_x)
        self.assertEqual(editor.field_vars["y"].get(), before_y)

    # ---------- 6b. v0.4 编辑窗口交互升级 ----------
    def test_single_apply_button_and_no_separate_apply(self):
        editor = self.open_with_flow(make_flow([{"type": "sleep", "ms": 10}]))
        self.assertEqual(editor.confirm_button.cget("text"), "应用修改")
        self.assertEqual(editor.cancel_button.cget("text"), "取消")
        self.assertFalse(hasattr(editor, "apply_button"))
        self.assertEqual(editor.select_same_button.cget("text"), "选中相同动作")
        self.assertEqual(editor.batch_delay_button.cget("text"), "应用到选中")

    def test_add_step_default_delay_50ms(self):
        editor = self.open_with_flow(make_flow([]))
        for step_type in ("mouse_move", "click", "drag", "scroll", "key", "text", "sleep"):
            editor.add_step(step_type)
            index = editor.selected_index
            self.assertEqual(
                editor.steps[index].get("delay_ms"), 50, "%s 新增未默认 50ms" % step_type
            )
            self.assertEqual(editor.field_vars["delay_ms"].get(), "50")
            self.assertEqual(self.row_values(editor, index)[3], "50")
        baseline = [["#2F6FEB"] * 5 for _ in range(5)]
        with mock.patch(
            "ui.pick_region",
            return_value=({"x": 10, "y": 20, "w": 40, "h": 40}, baseline),
        ):
            editor.add_step("wait_region")
        self.assertEqual(editor.steps[editor.selected_index]["delay_ms"], 50)
        self.assertEqual(editor.field_vars["delay_ms"].get(), "50")
        with mock.patch(
            "ui.pick_region",
            return_value=({"x": 30, "y": 40, "w": 40, "h": 40}, baseline),
        ):
            editor.add_step("wait_conditions")
        self.assertEqual(editor.steps[editor.selected_index]["type"], "wait_conditions")
        self.assertEqual(editor.steps[editor.selected_index]["delay_ms"], 50)
        self.assertEqual(editor.field_vars["delay_ms"].get(), "50")
        editor.add_step("stop_playback")
        self.assertEqual(editor.steps[editor.selected_index]["type"], "stop_playback")
        self.assertEqual(editor.steps[editor.selected_index]["delay_ms"], 50)
        self.assertEqual(editor.field_vars["delay_ms"].get(), "50")

    def test_modifiers_form_roundtrip(self):
        flow = make_flow(
            [
                {"type": "click", "x": 1, "y": 2},
                {
                    "type": "drag",
                    "x": 0,
                    "y": 0,
                    "to_x": 3,
                    "to_y": 4,
                    "modifiers": "shift",
                },
            ]
        )
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        self.assertEqual(editor.field_vars["modifiers"].get(), "")
        editor.field_vars["modifiers"].set("shift+ctrl")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["modifiers"], "ctrl+shift")
        self.assertIn("Ctrl+Shift+左键单击 (1, 2)", self.row_summary(editor, 0))
        editor.select_step(0)
        editor.field_vars["modifiers"].set("")
        self.assertTrue(editor.apply_form())
        self.assertNotIn("modifiers", editor.steps[0])

        editor.select_step(1)
        self.assertEqual(editor.field_vars["modifiers"].get(), "shift")
        editor.field_vars["modifiers"].set("ctrl+a")
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(editor.apply_form())
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "字段错误")
        self.assertEqual(editor.steps[1]["modifiers"], "shift")

    def test_multi_select_batch_delay(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 10},
                {"type": "click", "x": 1, "y": 2, "delay_ms": 100},
                {"type": "sleep", "ms": 20},
                {"type": "text", "text": "a"},
            ]
        )
        editor = self.open_with_flow(flow)
        self.assertEqual(str(editor.batch_delay_button["state"]), "disabled")
        editor.tree.selection_set(("0", "2"))
        editor.tree.focus("2")
        self.app.root.update()
        self.assertEqual(editor.selected_indices, [0, 2])
        self.assertEqual(editor.selected_index, 2)
        self.assertIn("已选中 2 项", editor.header_var.get())
        self.assertEqual(str(editor.batch_delay_button["state"]), "normal")
        self.assertEqual(str(editor.up_button["state"]), "disabled")
        self.assertEqual(str(editor.down_button["state"]), "disabled")
        self.assertEqual(str(editor.delete_button["state"]), "normal")

        editor.batch_delay_var.set("250")
        self.assertTrue(editor.apply_batch_delay())
        self.assertEqual(editor.steps[0]["delay_ms"], 250)
        self.assertEqual(editor.steps[2]["delay_ms"], 250)
        self.assertEqual(editor.steps[1]["delay_ms"], 100)
        self.assertEqual(editor.selected_indices, [0, 2])
        self.assertEqual(self.row_values(editor, 0)[3], "250")
        self.assertIn("已为 2 个动作设置等待时间 250 毫秒", self.app.status_var.get())

        editor.batch_delay_var.set("0")
        self.assertTrue(editor.apply_batch_delay())
        self.assertNotIn("delay_ms", editor.steps[0])
        self.assertNotIn("delay_ms", editor.steps[2])

        for bad in ("", "abc", "-5"):
            editor.batch_delay_var.set(bad)
            with mock.patch("ui.messagebox.showerror") as showerror:
                self.assertFalse(editor.apply_batch_delay())
                showerror.assert_called_once()
                self.assertEqual(showerror.call_args[0][0], "字段错误")

    def test_multi_select_delete_duplicate_toggle(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 1},
                {"type": "sleep", "ms": 2},
                {"type": "sleep", "ms": 3},
                {"type": "sleep", "ms": 4},
            ]
        )
        editor = self.open_with_flow(flow)
        editor.tree.selection_set(("0", "2"))
        editor.tree.focus("2")
        self.app.root.update()
        editor.toggle_enabled()
        self.assertFalse(model.is_enabled(editor.steps[0]))
        self.assertFalse(model.is_enabled(editor.steps[2]))
        self.assertTrue(model.is_enabled(editor.steps[1]))
        self.assertEqual(editor.selected_indices, [0, 2])

        editor.duplicate_selected()
        self.assertEqual(len(editor.steps), 6)
        self.assertEqual(editor.selected_indices, [3, 4])
        self.assertEqual(editor.steps[3], editor.steps[0])
        self.assertIsNot(editor.steps[3], editor.steps[0])
        self.assertEqual(editor.steps[4]["ms"], 3)

        editor.delete_selected()
        self.assertEqual(len(editor.steps), 4)
        self.assertEqual([step["ms"] for step in editor.steps], [1, 2, 3, 4])

    def test_select_same_steps_ignores_delay_enabled_comment(self):
        flow = make_flow(
            [
                {"type": "click", "x": 10, "y": 20, "delay_ms": 50},
                {
                    "type": "click",
                    "x": 10,
                    "y": 20,
                    "delay_ms": 500,
                    "enabled": False,
                    "comment": "备注",
                },
                {"type": "click", "x": 10, "y": 21},
                {"type": "click", "x": 10, "y": 20, "modifiers": "ctrl"},
                {"type": "sleep", "ms": 10},
            ]
        )
        editor = self.open_with_flow(flow)
        self.assertEqual(str(editor.select_same_button["state"]), "disabled")
        editor.select_step(0)
        self.assertEqual(str(editor.select_same_button["state"]), "normal")
        self.assertEqual(editor.select_same_steps(), 2)
        self.assertEqual(editor.selected_indices, [0, 1])
        self.assertEqual(editor.selected_index, 0)
        self.assertEqual(tuple(editor.tree.selection()), ("0", "1"))
        self.assertIn("已选中 2 个相同动作", self.app.status_var.get())
        self.assertIn("已选中 2 项", editor.header_var.get())

        editor.batch_delay_var.set("80")
        self.assertTrue(editor.apply_batch_delay())
        self.assertEqual(editor.steps[0]["delay_ms"], 80)
        self.assertEqual(editor.steps[1]["delay_ms"], 80)

        editor.select_step(3)
        self.assertEqual(editor.select_same_steps(), 1)
        self.assertEqual(editor.selected_indices, [3])

    def test_action_signature_normalizes_defaults(self):
        same_pairs = [
            (
                {"type": "click", "x": 10, "y": 20},
                {
                    "type": "click",
                    "x": 10,
                    "y": 20,
                    "button": "left",
                    "count": 1,
                    "delay_ms": 200,
                },
            ),
            (
                {"type": "key", "keys": "ctrl+c"},
                {"type": "key", "keys": "CTRL+C", "action": "press", "delay_ms": 50},
            ),
            (
                {
                    "type": "drag",
                    "x": 1,
                    "y": 2,
                    "to_x": 3,
                    "to_y": 4,
                    "duration_ms": 300,
                },
                {
                    "type": "drag",
                    "x": 1,
                    "y": 2,
                    "to_x": 3,
                    "to_y": 4,
                    "button": "left",
                    "duration_ms": 300,
                    "delay_ms": 10,
                },
            ),
            (
                {"type": "click", "x": 1, "y": 2, "modifiers": "shift+ctrl"},
                {
                    "type": "click",
                    "x": 1,
                    "y": 2,
                    "modifiers": "ctrl+shift",
                    "button": "left",
                    "count": 1,
                },
            ),
            (
                {"type": "sleep", "ms": 100},
                {"type": "sleep", "ms": 100.0, "comment": "x", "enabled": False},
            ),
        ]
        for left, right in same_pairs:
            self.assertEqual(
                ui._action_signature(left),
                ui._action_signature(right),
                (left, right),
            )
        different_pairs = [
            ({"type": "click", "x": 1, "y": 2}, {"type": "click", "x": 1, "y": 3}),
            (
                {"type": "click", "x": 1, "y": 2},
                {"type": "click", "x": 1, "y": 2, "count": 2},
            ),
            (
                {"type": "click", "x": 1, "y": 2},
                {"type": "click", "x": 1, "y": 2, "button": "right"},
            ),
            (
                {"type": "click", "x": 1, "y": 2},
                {"type": "click", "x": 1, "y": 2, "modifiers": "ctrl"},
            ),
            ({"type": "click"}, {"type": "click", "x": 0, "y": 0}),
            ({"type": "sleep", "ms": 100}, {"type": "sleep", "ms": 200}),
            (
                {"type": "drag", "x": 1, "y": 2, "to_x": 3, "to_y": 4, "duration_ms": 300},
                {"type": "drag", "x": 1, "y": 2, "to_x": 3, "to_y": 4, "duration_ms": 500},
            ),
        ]
        for left, right in different_pairs:
            self.assertNotEqual(
                ui._action_signature(left),
                ui._action_signature(right),
                (left, right),
            )

    def test_select_same_after_form_edit_and_batch_delay(self):
        flow = make_flow(
            [
                {"type": "click", "x": 10, "y": 20},
                {"type": "click", "x": 10, "y": 20},
                {"type": "key", "keys": "ctrl+c"},
                {"type": "key", "keys": "ctrl+c"},
                {
                    "type": "drag",
                    "x": 1,
                    "y": 2,
                    "to_x": 3,
                    "to_y": 4,
                    "duration_ms": 300,
                },
                {
                    "type": "drag",
                    "x": 1,
                    "y": 2,
                    "to_x": 3,
                    "to_y": 4,
                    "duration_ms": 300,
                },
            ]
        )
        editor = self.open_with_flow(flow)
        # 通过右侧表单修改执行前等待并应用：表单会把 button/count 等默认字段显式写回
        editor.select_step(0)
        editor.field_vars["delay_ms"].set("200")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["button"], "left")
        self.assertEqual(editor.steps[0]["count"], 1)
        self.assertEqual(editor.steps[0]["delay_ms"], 200)
        self.assertEqual(editor.select_same_steps(), 2)
        self.assertEqual(editor.selected_indices, [0, 1])

        # 批量等待后再次选中相同动作仍匹配
        editor.batch_delay_var.set("80")
        self.assertTrue(editor.apply_batch_delay())
        editor.select_step(0)
        self.assertEqual(editor.select_same_steps(), 2)
        self.assertEqual(editor.selected_indices, [0, 1])

        # 按键步骤：表单应用后补齐 action:"press"，仍与录制生成的按键步骤相同
        editor.select_step(2)
        editor.field_vars["delay_ms"].set("30")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[2]["action"], "press")
        self.assertEqual(editor.select_same_steps(), 2)
        self.assertEqual(editor.selected_indices, [2, 3])

        # 拖拽步骤：表单应用后补齐 button:"left"，仍匹配
        editor.select_step(4)
        editor.field_vars["delay_ms"].set("40")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[4]["button"], "left")
        self.assertEqual(editor.select_same_steps(), 2)
        self.assertEqual(editor.selected_indices, [4, 5])

    def test_clipboard_shortcuts(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 10},
                {"type": "click", "x": 1, "y": 2, "delay_ms": 50},
                {"type": "text", "text": "x"},
            ]
        )
        editor = self.open_with_flow(flow)
        self.assertTrue(editor.tree.bind("<Control-c>"))
        self.assertTrue(editor.tree.bind("<Control-v>"))
        self.assertTrue(editor.tree.bind("<Control-d>"))
        self.assertEqual(editor.bind("<Control-c>"), "")

        editor.select_step(1)
        self.assertEqual(editor._on_copy_key(), "break")
        self.assertEqual(len(editor._clipboard_steps), 1)
        expected_click = {
            "type": "click",
            "x": 1,
            "y": 2,
            "delay_ms": 50,
            "button": "left",
            "count": 1,
        }
        self.assertEqual(editor.steps[1], expected_click)
        editor.select_step(2)
        self.assertEqual(editor._on_paste_key(), "break")
        self.assertEqual(len(editor.steps), 4)
        self.assertEqual(editor.steps[3], expected_click)
        self.assertIsNot(editor.steps[3], editor.steps[1])
        self.assertEqual(editor.selected_index, 3)

        # 剪贴板保留，可重复粘贴到选中项之后
        editor.select_step(0)
        editor._on_paste_key()
        self.assertEqual(len(editor.steps), 5)
        self.assertEqual(editor.steps[1], expected_click)
        self.assertEqual(editor.selected_index, 1)

        # Ctrl+D 原地复制
        editor.select_step(0)
        self.assertEqual(editor._on_duplicate_key(), "break")
        self.assertEqual(len(editor.steps), 6)
        self.assertEqual(editor.selected_index, 1)
        self.assertEqual(editor.steps[1], editor.steps[0])

        # 多选复制粘贴
        editor.tree.selection_set(("0", "1"))
        editor.tree.focus("1")
        self.app.root.update()
        editor._on_copy_key()
        self.assertEqual(len(editor._clipboard_steps), 2)
        editor._on_paste_key()
        self.assertEqual(len(editor.steps), 8)
        self.assertEqual(editor.selected_indices, [2, 3])
        self.assertEqual(editor.steps[2], editor.steps[0])
        self.assertEqual(editor.steps[3], editor.steps[1])

        # 空剪贴板粘贴无操作
        editor._clipboard_steps = []
        before = len(editor.steps)
        self.assertFalse(editor.paste_clipboard())
        self.assertEqual(len(editor.steps), before)

    def test_reorder_steps_pure_function(self):
        steps = ["A", "B", "C", "D"]
        self.assertEqual(ui._reorder_steps(steps, [1], 3), ["A", "C", "B", "D"])
        self.assertEqual(ui._reorder_steps(steps, [1], 0), ["B", "A", "C", "D"])
        self.assertEqual(ui._reorder_steps(steps, [1], 4), ["A", "C", "D", "B"])
        self.assertEqual(ui._reorder_steps(steps, [1, 2], 0), ["B", "C", "A", "D"])
        self.assertEqual(ui._reorder_steps(steps, [1, 2], 4), ["A", "D", "B", "C"])
        self.assertEqual(ui._reorder_steps(steps, [2], 2), steps)
        self.assertEqual(ui._reorder_steps(steps, [], 2), steps)
        self.assertEqual(ui._reorder_steps(steps, [99], 2), steps)
        self.assertEqual(ui._reorder_steps(steps, [0, 1, 2, 3], 2), steps)
        self.assertEqual(ui._reorder_steps([], [0], 0), [])
        self.assertEqual(ui._reorder_steps(["A"], [0], 1), ["A"])
        self.assertEqual(ui._reorder_steps(steps, [3], -5), ["D", "A", "B", "C"])
        self.assertEqual(ui._reorder_steps(steps, [0], 99), ["B", "C", "D", "A"])

    def test_drag_reorder_single_row(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 1},
                {"type": "sleep", "ms": 2},
                {"type": "sleep", "ms": 3},
                {"type": "sleep", "ms": 4},
            ]
        )
        editor = self.open_with_flow(flow)
        editor.tree.see("3")
        self.app.root.update_idletasks()
        bbox0 = editor.tree.bbox("0")
        bbox3 = editor.tree.bbox("3")
        self.assertTrue(bbox0 and bbox3, "列表行未渲染")
        x = bbox0[0] + 20
        y0 = bbox0[1] + bbox0[3] // 2
        y3 = bbox3[1] + bbox3[3] - 1

        class Ev(object):
            pass

        ev = Ev()
        ev.x, ev.y = x, y0
        editor._on_tree_press(ev)
        ev.y = y3
        self.assertEqual(editor._on_tree_drag(ev), "break")
        self.assertTrue(editor._drag_state["dragging"])
        self.assertEqual(editor._drag_state["insert_at"], 4)
        self.assertEqual(editor._on_tree_release(ev), "break")
        self.assertEqual([step["ms"] for step in editor.steps], [2, 3, 4, 1])
        self.assertEqual(editor.selected_index, 3)
        self.assertEqual(editor.selected_indices, [3])
        self.assertEqual(self.row_values(editor, 3)[2], "固定等待 1 毫秒")

    def test_drag_reorder_multi_selection(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 1},
                {"type": "sleep", "ms": 2},
                {"type": "sleep", "ms": 3},
                {"type": "sleep", "ms": 4},
            ]
        )
        editor = self.open_with_flow(flow)
        editor.tree.selection_set(("0", "1"))
        editor.tree.focus("0")
        self.app.root.update()
        bbox0 = editor.tree.bbox("0")
        bbox3 = editor.tree.bbox("3")
        self.assertTrue(bbox0 and bbox3, "列表行未渲染")
        x = bbox0[0] + 20
        y0 = bbox0[1] + bbox0[3] // 2
        y3 = bbox3[1] + bbox3[3] - 1

        class Ev(object):
            pass

        ev = Ev()
        ev.x, ev.y = x, y0
        editor._on_tree_press(ev)
        ev.y = y3
        editor._on_tree_drag(ev)
        self.assertEqual(editor._drag_state["moving"], [0, 1])
        self.assertEqual(editor._drag_state["insert_at"], 4)
        editor._on_tree_release(ev)
        self.assertEqual([step["ms"] for step in editor.steps], [3, 4, 1, 2])
        self.assertEqual(editor.selected_indices, [2, 3])
        self.assertEqual(editor.selected_index, 2)

    def test_plain_click_on_tree_does_not_reorder(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 1},
                {"type": "sleep", "ms": 2},
            ]
        )
        editor = self.open_with_flow(flow)
        bbox0 = editor.tree.bbox("0")
        self.assertTrue(bbox0, "列表行未渲染")

        class Ev(object):
            pass

        ev = Ev()
        ev.x = bbox0[0] + 20
        ev.y = bbox0[1] + bbox0[3] // 2
        editor._on_tree_press(ev)
        editor._on_tree_release(ev)
        self.assertEqual([step["ms"] for step in editor.steps], [1, 2])
        self.assertIsNone(editor._drag_state)

    # ---------- 7. 从选中步骤回放 ----------
    def test_debug_playback_spy(self):
        app = self.app
        flow = make_flow(
            [
                {"type": "sleep", "ms": 5000},
                {"type": "sleep", "ms": 20},
            ]
        )
        editor = self.open_with_flow(flow)
        editor.select_step(1)
        calls = {}

        def fake_start_playback(flow=None, start_index=0, hide_main=False, on_finished=None):
            calls["flow"] = flow
            calls["start_index"] = start_index
            calls["hide_main"] = hide_main
            calls["on_finished"] = on_finished
            return True

        with mock.patch.object(app, "start_playback", side_effect=fake_start_playback):
            editor.start_debug_playback()
            app.root.update()
        self.assertIn("flow", calls, "未调用 start_playback")
        self.assertEqual(calls["start_index"], 1)
        self.assertIs(calls["hide_main"], True)
        self.assertTrue(callable(calls["on_finished"]))
        self.assertEqual(len(calls["flow"]["steps"]), 2)
        self.assertEqual(editor.state(), "withdrawn")
        calls["on_finished"](
            player.PlayResult(status="completed", executed_loops=1, total_steps=2, elapsed_ms=1.0)
        )
        app.root.update()
        self.assertEqual(editor.state(), "normal")

    def test_debug_playback_real(self):
        app = self.app
        flow = make_flow([{"type": "sleep", "ms": 20}])
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        editor.start_debug_playback()
        reached = pump(
            app.root,
            timeout=5.0,
            predicate=lambda: not app.playing and editor.state() == "normal",
        )
        self.assertTrue(reached, "调试回放未结束或编辑窗口未恢复")
        self.assertFalse(app.playing)
        self.assertEqual(editor.state(), "normal")
        self.assertEqual(app.root.state(), "normal")
        self.assertIs(app.editor, editor)

    def test_debug_playback_countdown_cancel_restores_editor(self):
        app = self.app
        app.config["playback"]["countdown_ms"] = "3000"
        editor = self.open_with_flow(make_flow([{"type": "sleep", "ms": 20}]))
        editor.select_step(0)
        editor.start_debug_playback()
        self.assertTrue(app.playing)
        self.assertTrue(app._counting_down)
        self.assertEqual(editor.state(), "withdrawn")
        app.stop_playback()
        pump(app.root, 0.2)
        self.assertFalse(app.playing)
        self.assertIn("已取消回放", app.status_var.get())
        self.assertEqual(editor.state(), "normal")
        self.assertIs(app.editor, editor)

    def test_debug_playback_esc_stop_restores_windows(self):
        app = self.app
        flow = make_flow([{"type": "sleep", "ms": 3000}])
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        editor.start_debug_playback()
        self.assertTrue(
            pump(
                app.root,
                predicate=lambda: app.playing and app.player_thread is not None,
                timeout=2.0,
            )
        )
        self.assertTrue(app._main_hidden_for_playback)
        self.assertEqual(editor.state(), "withdrawn")
        # 模拟双击 Esc：钩子线程只置位 stop_event 并入队
        app._on_esc_stop()
        reached = pump(
            app.root,
            timeout=5.0,
            predicate=lambda: not app.playing and editor.state() == "normal",
        )
        self.assertTrue(reached, "双击 Esc 退出后窗口未恢复")
        self.assertFalse(app._main_hidden_for_playback)
        self.assertEqual(app.root.state(), "normal")
        self.assertIs(app.editor, editor)
        self.assertIn("Esc", app.status_var.get())
        # 恢复后可再次从选中步骤回放
        editor.select_step(0)
        editor.start_debug_playback()
        self.assertTrue(pump(app.root, predicate=lambda: app.playing, timeout=2.0))
        app.stop_playback()
        self.assertTrue(
            pump(
                app.root,
                timeout=5.0,
                predicate=lambda: not app.playing and editor.state() == "normal",
            )
        )
        self.assertEqual(app.root.state(), "normal")


class TestEditorV05(unittest.TestCase):
    """v0.5：编辑自动保存/落盘/备份、多条件等待、终止回放与模态恢复。"""

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="macro_ui_editor_v05_")
        self.config_path = os.path.join(self.temp_dir, "macro.ini")
        self.log_path = os.path.join(self.temp_dir, "macro.log")
        model.save_config({}, self.config_path)
        config = model.load_config(self.config_path)
        config["playback"]["countdown_ms"] = "0"
        model.save_config(config, self.config_path)
        winapi.set_dpi_aware()
        self.app = ui.MacroApp(
            config_path=self.config_path,
            log_path=self.log_path,
            start_hotkeys=False,
        )
        self.app.root.update()
        self.baseline = [["#2F6FEB"] * 5 for _ in range(5)]

    def tearDown(self):
        try:
            self.app.close()
        except Exception:
            pass
        time.sleep(0.05)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def open_with_flow(self, flow, flow_path=None):
        self.app.flow = copy.deepcopy(flow)
        self.app.flow_path = flow_path
        editor = self.app.open_editor()
        self.assertIsNotNone(editor)
        self.app.root.update()
        return editor

    @staticmethod
    def row_values(editor, index):
        return tuple(editor.tree.item(str(index), "values"))

    def row_summary(self, editor, index):
        return self.row_values(editor, index)[2]

    def test_auto_save_on_switch_and_invalid_rollback(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 100},
                {"type": "click", "x": 10, "y": 20},
            ]
        )
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        editor.field_vars["ms"].set("321")
        # 点击其他动作 = 保存当前动作
        editor.tree.selection_set("1")
        editor.tree.focus("1")
        self.app.root.update()
        self.assertEqual(editor.selected_index, 1)
        self.assertEqual(editor.steps[0]["ms"], 321)
        self.assertEqual(self.row_summary(editor, 0), "固定等待 321 毫秒")

        # 表单非法：切换被拦下，弹“字段错误”，保留原选中与已填内容
        editor.select_step(0)
        editor.field_vars["ms"].set("abc")
        with mock.patch("ui.messagebox.showerror") as showerror:
            editor.tree.selection_set("1")
            editor.tree.focus("1")
            self.app.root.update()
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "字段错误")
        self.assertEqual(editor.selected_index, 0)
        self.assertEqual(tuple(editor.tree.selection()), ("0",))
        self.assertEqual(editor.field_vars["ms"].get(), "abc")
        self.assertEqual(editor.steps[0]["ms"], 321)

        # 修正后切换，自动保存成功
        editor.field_vars["ms"].set("456")
        editor.select_step(1)
        self.assertEqual(editor.selected_index, 1)
        self.assertEqual(editor.steps[0]["ms"], 456)

        # 取消恢复编辑前备份（包含自动保存过的修改）
        editor.cancel()
        self.app.root.update()
        self.assertIsNone(self.app.editor)
        self.assertEqual(self.app.flow["steps"][0]["ms"], 100)
        self.assertIsNone(self.app.flow_path)
        self.assertIn("已取消编辑", self.app.status_var.get())

    def test_auto_save_before_operations_and_invalid_blocks(self):
        flow = make_flow(
            [
                {"type": "sleep", "ms": 10},
                {"type": "sleep", "ms": 20},
            ]
        )
        editor = self.open_with_flow(flow)
        editor.select_step(0)
        editor.field_vars["ms"].set("77")
        editor.toggle_enabled()
        self.assertEqual(editor.steps[0]["ms"], 77)
        self.assertFalse(model.is_enabled(editor.steps[0]))
        self.assertEqual(editor.selected_index, 0)

        editor.field_vars["ms"].set("bad")
        with mock.patch("ui.messagebox.showerror") as showerror:
            editor.delete_selected()
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "字段错误")
        self.assertEqual(len(editor.steps), 2)
        self.assertEqual(editor.selected_index, 0)
        self.assertEqual(editor.field_vars["ms"].get(), "bad")
        self.assertEqual(editor.steps[0]["ms"], 77)

        editor.field_vars["ms"].set("88")
        editor.batch_delay_var.set("123")
        self.assertTrue(editor.apply_batch_delay())
        self.assertEqual(editor.steps[0]["ms"], 88)
        self.assertEqual(editor.steps[0]["delay_ms"], 123)

    def test_confirm_persists_existing_flow_path(self):
        app = self.app
        flow = make_flow([{"type": "sleep", "ms": 10}])
        flow_path = os.path.join(self.temp_dir, "flow.macro.json")
        model.save_flow(flow_path, flow)
        editor = self.open_with_flow(flow, flow_path=flow_path)
        editor.select_step(0)
        editor.field_vars["ms"].set("250")
        editor.field_vars["comment"].set("关键步骤")
        editor.confirm()
        app.root.update()
        self.assertIsNone(app.editor)
        self.assertEqual(app.flow["steps"][0]["ms"], 250)
        with open(flow_path, "r", encoding="utf-8") as handle:
            raw_text = handle.read()
        self.assertIn(
            '<1> {"comment": "关键步骤", "type": "sleep", "ms": 250', raw_text
        )
        saved = model.load_flow(flow_path)
        self.assertEqual(saved["steps"][0]["ms"], 250)
        self.assertEqual(model.validate_flow(saved), [])
        self.assertIn("编辑已应用并已保存", app.status_var.get())

    def test_confirm_save_failure_keeps_window_and_backup(self):
        app = self.app
        flow = make_flow([{"type": "sleep", "ms": 10}])
        flow_path = os.path.join(self.temp_dir, "flow.macro.json")
        model.save_flow(flow_path, flow)
        editor = self.open_with_flow(flow, flow_path=flow_path)
        editor.select_step(0)
        editor.field_vars["ms"].set("250")
        with open(flow_path, "rb") as handle:
            original = handle.read()
        with mock.patch(
            "ui.model.save_flow", side_effect=OSError("磁盘只读")
        ), mock.patch("ui.messagebox.showerror") as showerror:
            editor.confirm()
            app.root.update()
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "保存失败")
        self.assertIs(app.editor, editor)
        self.assertIsNotNone(app._editor_backup)
        self.assertEqual(app.flow["steps"][0]["ms"], 10)
        self.assertEqual(app.flow_path, flow_path)
        with open(flow_path, "rb") as handle:
            self.assertEqual(handle.read(), original)
        # 取消仍能恢复备份
        editor.cancel()
        app.root.update()
        self.assertIsNone(app.editor)
        self.assertEqual(app.flow["steps"][0]["ms"], 10)
        self.assertEqual(app.flow_path, flow_path)

    def test_wait_conditions_form_and_apply(self):
        editor = self.open_with_flow(make_flow([]))
        region_a = {"x": 10, "y": 20, "w": 40, "h": 30}
        region_b = {"x": 100, "y": 120, "w": 50, "h": 60}
        with mock.patch(
            "ui.pick_region", return_value=(region_a, self.baseline)
        ) as pick:
            editor.new_type_var.set("多条件等待")
            editor.add_step()
        self.assertEqual(pick.call_count, 1)
        self.assertEqual(len(editor.steps), 1)
        step = editor.steps[0]
        self.assertEqual(step["type"], "wait_conditions")
        self.assertEqual(step["delay_ms"], 50)
        self.assertEqual(len(step["conditions"]), 1)
        self.assertEqual(step["conditions"][0]["region"], region_a)
        self.assertEqual(editor.selected_index, 0)
        self.assertIsNotNone(editor.conditions_tree)
        self.assertEqual(len(editor.conditions_tree.get_children()), 1)
        self.assertIn("多条件等待 1 项", self.row_summary(editor, 0))
        self.assertIn("继续本工作流", self.row_summary(editor, 0))
        self.assertIn("cond_x", editor.field_vars)
        self.assertEqual(editor.field_vars["cond_x"].get(), "10")
        self.assertIn("cond_y", editor.field_vars)

        # 修改第一个条件参数，再添加第二个条件
        editor.field_vars["cond_tolerance"].set("20")
        editor.field_vars["cond_min_match_ratio"].set("0.8")
        editor.field_vars["cond_stable_hits"].set("3")
        editor.field_vars["cond_mode"].set("等待消失")
        with mock.patch(
            "ui.pick_region", return_value=(region_b, self.baseline)
        ) as pick2:
            editor._add_condition()
        self.assertEqual(pick2.call_count, 1)
        self.assertEqual(len(editor._conditions), 2)
        self.assertEqual(editor._condition_index, 1)
        self.assertEqual(len(editor.conditions_tree.get_children()), 2)
        self.assertEqual(editor._conditions[0]["mode"], "not_match")
        self.assertEqual(editor._conditions[0]["tolerance"], 20)
        self.assertEqual(editor._conditions[0]["min_match_ratio"], 0.8)
        self.assertEqual(editor._conditions[0]["stable_hits"], 3)
        self.assertEqual(editor._conditions[1]["region"], region_b)

        # 上移第二个条件 → 顺序 [B, A]，当前选中第 1 项
        editor._move_condition(-1)
        self.assertEqual(editor._condition_index, 0)
        self.assertEqual(editor._conditions[0]["region"], region_b)
        self.assertEqual(editor._conditions[1]["region"], region_a)

        # 重新拾取所选条件
        new_region = {"x": 200, "y": 210, "w": 45, "h": 55}
        with mock.patch(
            "ui.pick_region", return_value=(new_region, self.baseline)
        ) as pick3:
            editor._repick_condition()
        self.assertEqual(pick3.call_count, 1)
        self.assertEqual(editor._conditions[0]["region"], new_region)

        # 删除所选条件，保留原来的条件 A
        editor._delete_condition()
        self.assertEqual(len(editor._conditions), 1)
        self.assertEqual(editor._condition_index, 0)
        self.assertEqual(editor._conditions[0]["region"], region_a)

        # 满足后调用其他动作流，选择目标文件
        target_path = os.path.join(self.temp_dir, "target.macro.json")
        model.save_flow(target_path, make_flow([{"type": "sleep", "ms": 1}]))
        self.assertEqual(str(editor._target_flow_entry["state"]), "disabled")
        editor.field_vars["on_match"].set("调用其他动作流")
        editor._update_target_flow_state()
        self.assertEqual(str(editor._target_flow_entry["state"]), "normal")
        with mock.patch(
            "ui.filedialog.askopenfilename", return_value=target_path
        ) as ask:
            editor._choose_target_flow()
        self.assertEqual(ask.call_count, 1)
        self.assertEqual(editor.field_vars["target_flow"].get(), target_path)
        self.assertEqual(editor.field_vars["on_match"].get(), "调用其他动作流")
        editor.field_vars["poll_ms"].set("50")
        editor.field_vars["timeout_ms"].set("2000")
        editor.field_vars["on_timeout"].set("超时后继续")
        self.assertTrue(editor.apply_form())

        saved = editor.steps[0]
        self.assertEqual(len(saved["conditions"]), 1)
        saved_cond = saved["conditions"][0]
        self.assertEqual(saved_cond["region"], region_a)
        self.assertEqual(saved_cond["mode"], "not_match")
        self.assertEqual(saved_cond["tolerance"], 20)
        self.assertEqual(saved_cond["min_match_ratio"], 0.8)
        self.assertEqual(saved_cond["stable_hits"], 3)
        self.assertEqual(saved["on_match"], "call_flow")
        self.assertEqual(saved["target_flow"], target_path)
        self.assertEqual(saved["poll_ms"], 50)
        self.assertEqual(saved["timeout_ms"], 2000)
        self.assertEqual(saved["on_timeout"], "continue")
        self.assertEqual(model.validate_step(saved, 0), [])
        self.assertIn("调用动作流 %s" % target_path, self.row_summary(editor, 0))

        # 条件表单校验失败时不改原步骤
        before = copy.deepcopy(editor.steps[0])
        editor.field_vars["cond_x"].set("bad")
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(editor.apply_form())
            showerror.assert_called_once()
        self.assertEqual(editor.steps[0], before)

    def test_wait_conditions_test_button(self):
        editor = self.open_with_flow(make_flow([]))
        cond1 = model.make_wait_condition(
            {"x": 10, "y": 20, "w": 40, "h": 40}, self.baseline, "match"
        )
        cond2 = model.make_wait_condition(
            {"x": 100, "y": 120, "w": 40, "h": 40}, self.baseline, "not_match"
        )
        step = model.make_wait_conditions_step([cond1, cond2], "continue", "")
        step["poll_ms"] = 50
        editor.steps[:] = [step]
        editor.flow["steps"] = editor.steps
        editor.refresh_list(select_index=0)
        editor.select_step(0)

        def fake_eval(region, baseline, tolerance, min_match_ratio):
            if region["x"] == 10:
                return vision.RegionEvaluation(
                    hit_count=25,
                    total=25,
                    ratio=1.0,
                    hits=[True] * 25,
                    matches_baseline=True,
                    invalid_count=0,
                    all_invalid=False,
                )
            return vision.RegionEvaluation(
                hit_count=5,
                total=25,
                ratio=0.2,
                hits=[False] * 25,
                matches_baseline=False,
                invalid_count=0,
                all_invalid=False,
            )

        with mock.patch("ui.vision.evaluate_region", side_effect=fake_eval) as fake:
            editor.start_or_stop_test()
            pump(self.app.root, 0.25)
            result = editor.test_result_var.get()
            self.assertIn("条件 1：匹配 25/25 = 100.0%（匹配基准）", result)
            self.assertIn("条件 2：匹配 5/25 = 20.0%（不匹配基准）", result)
            self.assertEqual(
                editor.test_canvas.itemcget(editor._test_cells[0], "fill").lower(),
                "#3cb371",
            )
            # 选中第二个条件后，网格绘制所选条件的命中情况
            editor.conditions_tree.selection_set("1")
            editor.conditions_tree.focus("1")
            editor._on_condition_select()
            pump(self.app.root, 0.2)
            self.assertEqual(
                editor.test_canvas.itemcget(editor._test_cells[0], "fill").lower(),
                "#dc143c",
            )
            editor.start_or_stop_test()
        self.assertEqual(editor.test_button.cget("text"), "测试")
        self.assertGreaterEqual(fake.call_count, 2)

    def test_add_stop_playback_step(self):
        editor = self.open_with_flow(make_flow([]))
        editor.new_type_var.set("终止回放")
        editor.add_step()
        self.assertEqual(len(editor.steps), 1)
        step = editor.steps[0]
        self.assertEqual(step["type"], "stop_playback")
        self.assertEqual(step["delay_ms"], 50)
        self.assertEqual(editor.selected_index, 0)
        self.assertEqual(editor.header_var.get(), "第 1 步：终止回放")
        self.assertEqual(self.row_summary(editor, 0), "终止回放")
        editor.field_vars["comment"].set("结束")
        self.assertTrue(editor.apply_form())
        self.assertEqual(editor.steps[0]["comment"], "结束")
        self.assertIn("注释：结束", self.row_summary(editor, 0))
        self.assertEqual(model.validate_step(editor.steps[0], 0), [])

    def test_modal_editor_hidden_releases_grab_and_restores(self):
        app = self.app
        editor = self.open_with_flow(make_flow([{"type": "sleep", "ms": 10}]))
        self.assertEqual(str(editor.grab_current()), str(editor))
        editor.withdraw()
        app.root.update()
        self.assertIsNone(app.root.grab_current())
        editor.deiconify()
        app.root.update()
        self.assertEqual(str(editor.grab_current()), str(editor))
        # 再次隐藏后通过主窗口焦点恢复活动模态子窗口
        editor.withdraw()
        app.root.update()
        app._on_root_focus()
        reached = pump(
            app.root,
            timeout=1.0,
            predicate=lambda: editor.state() == "normal",
        )
        self.assertTrue(reached, "主窗口获得焦点后未恢复编辑窗口")
        app.root.update()
        self.assertEqual(str(editor.grab_current()), str(editor))
        editor.cancel()
        app.root.update()
        self.assertIsNone(app.editor)

    def test_open_editor_reuses_restores_and_cleans_stale_reference(self):
        app = self.app
        app.flow = make_flow([{"type": "sleep", "ms": 10}])
        editor = app.open_editor()
        app.root.update()
        editor.withdraw()
        app.root.update()
        again = app.open_editor()
        self.assertIs(again, editor)
        app.root.update()
        self.assertEqual(editor.state(), "normal")
        self.assertEqual(str(editor.grab_current()), str(editor))

        editor.destroy()
        app.root.update()
        self.assertIs(app.editor, editor)
        reopened = app.open_editor()
        self.assertIsNotNone(reopened)
        self.assertIsNot(reopened, editor)
        self.assertIs(app.editor, reopened)
        reopened.cancel()
        app.root.update()
        self.assertIsNone(app.editor)


class TestPickRegion(unittest.TestCase):
    def setUp(self):
        winapi.set_dpi_aware()
        self.temp_dir = tempfile.mkdtemp(prefix="macro_pick_region_")

    def tearDown(self):
        time.sleep(0.05)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    @staticmethod
    def _find_overlay(root):
        import tkinter as tk

        for child in root.winfo_children():
            if isinstance(child, tk.Toplevel):
                return child
        return None

    def test_pick_region_real_overlay_drag_and_color(self):
        import tkinter as tk

        root = tk.Tk()
        try:
            root.title("pick_region_target")
            root.overrideredirect(True)
            root.geometry("300x200+300+250")
            root.configure(bg="#2F6FEB")
            try:
                root.attributes("-topmost", True)
            except Exception:
                pass
            root.update()
            time.sleep(0.3)
            root.update()

            screen = winapi.get_screen_size()

            def send_mouse(x, y, flag):
                winapi.send_inputs(
                    [winapi.mouse_abs_input(int(x), int(y), int(flag), screen)]
                )

            def drag_start():
                send_mouse(350, 300, winapi.MOUSEEVENTF_MOVE)
                root.after(80, drag_down)

            def drag_down():
                send_mouse(350, 300, winapi.MOUSEEVENTF_LEFTDOWN)
                root.after(80, drag_move_1)

            def drag_move_1():
                send_mouse(380, 325, winapi.MOUSEEVENTF_MOVE)
                root.after(80, drag_move_2)

            def drag_move_2():
                send_mouse(410, 350, winapi.MOUSEEVENTF_MOVE)
                root.after(80, drag_up)

            def drag_up():
                send_mouse(410, 350, winapi.MOUSEEVENTF_LEFTUP)

            def emergency_cancel():
                overlay = self._find_overlay(root)
                if overlay is not None:
                    try:
                        overlay.event_generate("<Escape>")
                    except Exception:
                        pass

            root.after(400, drag_start)
            root.after(3000, emergency_cancel)
            result = ui.pick_region(root)
            self.assertIsNotNone(result, "真实遮罩拖动未返回结果（SendInput 可能未送达）")
            region, baseline = result
            self.assertLessEqual(abs(region["x"] - 350), 10, region)
            self.assertLessEqual(abs(region["y"] - 300), 10, region)
            self.assertLessEqual(abs(region["w"] - 60), 12, region)
            self.assertLessEqual(abs(region["h"] - 50), 12, region)
            self.assertEqual(len(baseline), 5)
            for row in baseline:
                self.assertEqual(len(row), 5)
            for row in baseline:
                for color in row:
                    self.assertEqual(
                        color,
                        "#2F6FEB",
                        "采样颜色被压暗或偏色：%r" % (baseline,),
                    )
            self.assertEqual(baseline[2][2], "#2F6FEB")
        finally:
            try:
                root.destroy()
            except Exception:
                pass

    def test_pick_region_escape_cancels(self):
        import tkinter as tk

        root = tk.Tk()
        try:
            root.geometry("200x150+100+100")
            root.update()
            time.sleep(0.2)
            root.update()

            def press_escape():
                overlay = self._find_overlay(root)
                if overlay is not None:
                    overlay.event_generate("<Escape>")
                else:
                    root.after(100, press_escape)

            root.after(300, press_escape)
            root.after(3000, press_escape)
            self.assertIsNone(ui.pick_region(root))
        finally:
            try:
                root.destroy()
            except Exception:
                pass

    def test_pick_point_real_overlay_click(self):
        import tkinter as tk

        root = tk.Tk()
        try:
            root.title("pick_point_target")
            root.overrideredirect(True)
            root.geometry("300x200+300+250")
            root.configure(bg="#2F6FEB")
            root.update()
            time.sleep(0.3)
            root.update()

            screen = winapi.get_screen_size()

            def send_mouse(x, y, flag):
                winapi.send_inputs(
                    [winapi.mouse_abs_input(int(x), int(y), int(flag), screen)]
                )

            def click_move():
                send_mouse(350, 300, winapi.MOUSEEVENTF_MOVE)
                root.after(100, click_down)

            def click_down():
                send_mouse(350, 300, winapi.MOUSEEVENTF_LEFTDOWN)
                root.after(100, click_up)

            def click_up():
                send_mouse(350, 300, winapi.MOUSEEVENTF_LEFTUP)

            def emergency_cancel():
                overlay = self._find_overlay(root)
                if overlay is not None:
                    try:
                        overlay.event_generate("<Escape>")
                    except Exception:
                        pass

            root.after(400, click_move)
            root.after(3000, emergency_cancel)
            result = ui.pick_point(root)
            pump(root, 0.2)
            self.assertIsNotNone(result, "真实遮罩点击未返回结果（SendInput 可能未送达）")
            x, y = result
            self.assertLessEqual(abs(int(x) - 350), 2, result)
            self.assertLessEqual(abs(int(y) - 300), 2, result)
        finally:
            try:
                root.destroy()
            except Exception:
                pass

    def test_pick_point_escape_cancels(self):
        import tkinter as tk

        root = tk.Tk()
        try:
            root.geometry("200x150+100+100")
            root.update()
            time.sleep(0.2)
            root.update()

            def press_escape():
                overlay = self._find_overlay(root)
                if overlay is not None:
                    overlay.event_generate("<Escape>")
                else:
                    root.after(100, press_escape)

            root.after(300, press_escape)
            root.after(3000, press_escape)
            self.assertIsNone(ui.pick_point(root))
        finally:
            try:
                root.destroy()
            except Exception:
                pass

    def test_pick_region_too_small_warns(self):
        import tkinter as tk

        root = tk.Tk()
        try:
            root.geometry("200x150+100+100")
            root.update()
            time.sleep(0.2)
            root.update()

            def tiny_drag():
                overlay = self._find_overlay(root)
                if overlay is None:
                    root.after(100, tiny_drag)
                    return
                overlay.event_generate(
                    "<ButtonPress-1>", x=350, y=300, rootx=350, rooty=300
                )
                overlay.event_generate(
                    "<B1-Motion>", x=352, y=301, rootx=352, rooty=301
                )
                overlay.event_generate(
                    "<ButtonRelease-1>", x=352, y=301, rootx=352, rooty=301
                )

            root.after(300, tiny_drag)
            with mock.patch("ui.messagebox.showwarning") as showwarning:
                self.assertIsNone(ui.pick_region(root))
                showwarning.assert_called_once()
                self.assertEqual(showwarning.call_args[0][0], "区域太小")
        finally:
            try:
                root.destroy()
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
