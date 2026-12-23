# -*- coding: utf-8 -*-
"""ui.py 主窗口（MacroApp）与 main.py 的测试（Wine + Xvfb）。"""
import copy
import os
import queue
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

import estop  # noqa: E402
import model  # noqa: E402
import player  # noqa: E402
import recorder  # noqa: E402
import ui  # noqa: E402
import winapi  # noqa: E402


def pump(root, seconds=0.2, predicate=None, timeout=None):
    """泵 Tk 事件直到 predicate 为真或超时；不调用 mainloop。"""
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


def make_flow(steps, name="test", settings=None, screen=None):
    flow = model.new_flow(name, screen or winapi.get_screen_size())
    flow["settings"] = dict(settings) if settings is not None else dict(model.DEFAULT_SETTINGS)
    flow["steps"] = copy.deepcopy(steps)
    return flow


class FakeRecorder:
    instances = []
    fail_on_start = None

    def __init__(self, config):
        self.config = config
        self.steps = []
        self.started = False
        self.stopped = False
        self.last_error = None
        self.insert_requests = 0
        FakeRecorder.instances.append(self)

    def start(self):
        if FakeRecorder.fail_on_start is not None:
            raise FakeRecorder.fail_on_start
        self.started = True

    def stop(self):
        self.stopped = True
        return copy.deepcopy(self.steps)

    def get_steps(self):
        return copy.deepcopy(self.steps)

    def request_insert_wait_at_cursor(self):
        self.insert_requests += 1


class StopRaisesRecorder(FakeRecorder):
    def stop(self):
        raise RuntimeError("停止录制异常")


class TestMacroApp(unittest.TestCase):
    def setUp(self):
        winapi.set_dpi_aware()
        FakeRecorder.instances = []
        FakeRecorder.fail_on_start = None
        self.temp_dir = tempfile.mkdtemp(prefix="macro_ui_main_")
        self.config_path = os.path.join(self.temp_dir, "macro.ini")
        self.log_path = os.path.join(self.temp_dir, "macro.log")
        model.save_config({}, self.config_path)
        # 默认关闭倒计时：既有用例验证的是"受理后立即开播"路径
        config = model.load_config(self.config_path)
        config["playback"]["countdown_ms"] = "0"
        model.save_config(config, self.config_path)
        self.apps = []

    def tearDown(self):
        for app in reversed(self.apps):
            try:
                app.close()
            except Exception:
                pass
        time.sleep(0.05)
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def make_app(self, start_hotkeys=False):
        app = ui.MacroApp(
            config_path=self.config_path,
            log_path=self.log_path,
            start_hotkeys=start_hotkeys,
        )
        self.apps.append(app)
        return app

    @staticmethod
    def patch_esc_watcher():
        """让 Esc 监视器不安装真实钩子，只验证界面状态流转。"""
        return mock.patch.multiple(
            estop.EscStopWatcher,
            start=lambda self: None,
            stop=lambda self, timeout=1.5: None,
        )

    def read_log(self):
        with open(self.log_path, "r", encoding="utf-8") as handle:
            return handle.read()

    # ---------- 1. 构造与控件 ----------
    def test_construct_and_widgets(self):
        app = self.make_app()
        app.root.update()
        self.assertEqual(app.root.title(), "tiny+")
        self.assertEqual(app.status_var.get(), "就绪")
        self.assertEqual(app.record_button.cget("text"), "录制")
        self.assertEqual(app.play_button.cget("text"), "回放")
        self.assertEqual(app.open_button.cget("text"), "导入")
        self.assertEqual(app.save_button.cget("text"), "导出")
        self.assertEqual(app.edit_button.cget("text"), "编辑")
        self.assertEqual(app.help_button.cget("text"), "帮助")
        self.assertEqual(app.file_info_var.get(), "当前：未导入动作流")
        self.assertEqual(app.speed_var.get(), "1.0")
        self.assertEqual(app.loops_var.get(), "1")
        self.assertEqual(app.interval_var.get(), "0")
        self.assertIsNone(app.flow)
        self.assertIsNone(app.flow_path)
        self.assertFalse(app.recording)
        self.assertFalse(app.playing)
        self.assertIsNone(app.editor)
        self.assertIsNone(app.help_window)
        self.assertEqual(app.hotkeys, None)
        for button in (
            app.record_button,
            app.play_button,
            app.open_button,
            app.save_button,
            app.edit_button,
            app.help_button,
        ):
            self.assertEqual(str(button["state"]), "normal")
        app.close()
        # close 幂等
        app.close()

    # ---------- 2. 录制流程 ----------
    def test_recording_with_fake_recorder(self):
        with mock.patch("ui.Recorder", FakeRecorder):
            app = self.make_app()
            self.assertTrue(app.start_recording())
            self.assertTrue(app.recording)
            self.assertEqual(app.record_button.cget("text"), "停止录制")
            self.assertEqual(str(app.record_button["state"]), "normal")
            for button in (
                app.play_button,
                app.open_button,
                app.save_button,
                app.edit_button,
                app.help_button,
            ):
                self.assertEqual(str(button["state"]), "disabled")
            self.assertEqual(len(FakeRecorder.instances), 1)
            fake = FakeRecorder.instances[0]
            self.assertTrue(fake.started)
            self.assertEqual(fake.config, app.config)

            app.speed_var.set("2.0")
            app.loops_var.set("3")
            app.interval_var.set("250")
            fake.steps.append({"type": "sleep", "ms": 50})
            reached = pump(
                app.root,
                timeout=1.0,
                predicate=lambda: "录制中" in app.status_var.get()
                and "1 步" in app.status_var.get(),
            )
            self.assertTrue(reached, "状态栏未更新录制步数：%s" % app.status_var.get())
            self.assertIn("录制中", app.status_var.get())

            # 等待条件插入失败提示
            fake.last_error = "采样失败: 取色无效"
            reached = pump(
                app.root,
                timeout=1.0,
                predicate=lambda: "等待条件插入失败" in app.status_var.get(),
            )
            self.assertTrue(reached, "状态栏未显示插入失败：%s" % app.status_var.get())
            fake.last_error = None
            fake.steps.append({"type": "click", "x": 10, "y": 20})
            reached = pump(
                app.root,
                timeout=1.0,
                predicate=lambda: "2 步" in app.status_var.get(),
            )
            self.assertTrue(reached)

            app.stop_recording()
            self.assertFalse(app.recording)
            self.assertIsNone(app.recorder)
            self.assertTrue(fake.stopped)
            self.assertEqual(model.validate_flow(app.flow), [])
            self.assertEqual(
                app.flow["steps"],
                [{"type": "sleep", "ms": 50}, {"type": "click", "x": 10, "y": 20}],
            )
            self.assertEqual(
                app.flow["settings"],
                {"speed": 2.0, "loops": 3, "loop_interval_ms": 250},
            )
            self.assertIsNone(app.flow_path)
            self.assertIn("录制完成", app.status_var.get())
            self.assertIn("未导出", app.status_var.get())
            self.assertEqual(app.record_button.cget("text"), "录制")
            for button in (
                app.play_button,
                app.open_button,
                app.save_button,
                app.edit_button,
                app.help_button,
            ):
                self.assertEqual(str(button["state"]), "normal")
            # 非录制状态 stop_recording 无副作用
            app.stop_recording()
            self.assertIn("录制完成", app.status_var.get())

    def test_recording_start_failure_shows_error(self):
        FakeRecorder.fail_on_start = recorder.RecorderError("安装低级钩子失败")
        with mock.patch("ui.Recorder", FakeRecorder), mock.patch(
            "ui.messagebox.showerror"
        ) as showerror:
            app = self.make_app()
            self.assertFalse(app.start_recording())
            self.assertFalse(app.recording)
            self.assertIsNone(app.recorder)
            self.assertEqual(app.record_button.cget("text"), "录制")
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "录制失败")
            self.assertEqual(showerror.call_args[0][1], "安装低级钩子失败")

    def test_recording_stop_exception_restores_ui(self):
        with mock.patch("ui.Recorder", StopRaisesRecorder):
            app = self.make_app()
            self.assertTrue(app.start_recording())
            fake = FakeRecorder.instances[0]
            fake.steps.append({"type": "sleep", "ms": 10})
            app.stop_recording()
            self.assertFalse(app.recording)
            self.assertIsNone(app.recorder)
            self.assertEqual(app.record_button.cget("text"), "录制")
            self.assertEqual(str(app.play_button["state"]), "normal")
            self.assertEqual(app.flow["steps"], [{"type": "sleep", "ms": 10}])

    # ---------- 3. 设置校验 ----------
    def test_settings_validation(self):
        app = self.make_app()
        flow = make_flow(
            [{"type": "sleep", "ms": 10}],
            settings={"speed": 1.5, "loops": 2, "loop_interval_ms": 30},
        )
        app.flow = flow
        original_settings = copy.deepcopy(app.flow["settings"])
        cases = [
            ("speed_var", "abc"),
            ("speed_var", "0"),
            ("speed_var", "20"),
            ("speed_var", "nan"),
            ("loops_var", "1.5"),
            ("loops_var", "-1"),
            ("loops_var", ""),
            ("interval_var", "-1"),
            ("interval_var", "1.5"),
        ]
        with mock.patch("ui.messagebox.showerror") as showerror:
            for index, (var_name, value) in enumerate(cases):
                app.speed_var.set("1.0")
                app.loops_var.set("1")
                app.interval_var.set("0")
                getattr(app, var_name).set(value)
                self.assertFalse(
                    app.sync_settings_from_ui(strict=True),
                    "应拒绝 %s=%r" % (var_name, value),
                )
                self.assertEqual(showerror.call_count, index + 1)
                self.assertEqual(showerror.call_args[0][0], "设置错误")
                self.assertEqual(app.flow["settings"], original_settings)

        app.speed_var.set("abc")
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(app.sync_settings_from_ui(strict=False))
            showerror.assert_not_called()
        self.assertEqual(app.flow["settings"], original_settings)

        app.speed_var.set("2.5")
        app.loops_var.set("0")
        app.interval_var.set("150")
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertTrue(app.sync_settings_from_ui(strict=True))
            showerror.assert_not_called()
        self.assertEqual(
            app.flow["settings"], {"speed": 2.5, "loops": 0, "loop_interval_ms": 150}
        )
        self.assertEqual(app.flow["meta"], flow["meta"])

    # ---------- 4. 导入 / 导出 ----------
    def test_open_and_save(self):
        app = self.make_app()
        flow = make_flow(
            [{"type": "sleep", "ms": 20}, {"type": "click", "x": 10, "y": 20}],
            name="预置流程",
            settings={"speed": 2.0, "loops": 3, "loop_interval_ms": 50},
        )
        path = os.path.join(self.temp_dir, "preset.macro.json")
        model.save_flow(path, flow)

        self.assertTrue(app.open_file(path))
        self.assertEqual(app.flow, flow)
        self.assertEqual(app.flow_path, path)
        self.assertEqual(app.speed_var.get(), "2.0")
        self.assertEqual(app.loops_var.get(), "3")
        self.assertEqual(app.interval_var.get(), "50")
        self.assertIn("已导入", app.status_var.get())
        self.assertIn("preset.macro.json", app.status_var.get())
        self.assertIn("（2 步）", app.status_var.get())
        self.assertIn("preset.macro.json", app.file_info_var.get())
        self.assertEqual(app.config["ui"]["last_file"], path)
        persisted = model.load_config(self.config_path)
        self.assertEqual(persisted["ui"]["last_file"], path)

        bad_path = os.path.join(self.temp_dir, "bad.macro.json")
        with open(bad_path, "w", encoding="utf-8") as handle:
            handle.write("{ not json")
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(app.open_file(bad_path))
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "导入失败")
        self.assertEqual(app.flow, flow)
        self.assertEqual(app.flow_path, path)

        bad_schema = os.path.join(self.temp_dir, "bad_schema.macro.json")
        with open(bad_schema, "w", encoding="utf-8") as handle:
            handle.write('{"format": "wrong", "version": 1, "steps": []}')
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(app.open_file(bad_schema))
            showerror.assert_called_once()
            self.assertIn("格式标识", showerror.call_args[0][1])
        self.assertEqual(app.flow, flow)

        # 导入对话框取消
        with mock.patch("ui.filedialog.askopenfilename", return_value="") as askopen:
            self.assertFalse(app.open_file())
            askopen.assert_called_once()
            self.assertEqual(askopen.call_args[1]["title"], "导入动作流")
            filetypes = askopen.call_args[1]["filetypes"]
            self.assertIn(("动作流文件", "*.macro.json"), filetypes)
            self.assertIn(("JSON 文件", "*.json"), filetypes)
            self.assertIn(("所有文件", "*.*"), filetypes)

        app.speed_var.set("1.5")
        new_path = os.path.join(self.temp_dir, "saved.macro.json")
        self.assertTrue(app.save_file(new_path))
        self.assertTrue(os.path.exists(new_path))
        loaded = model.load_flow(new_path)
        self.assertEqual(loaded["steps"], flow["steps"])
        self.assertEqual(loaded["settings"]["speed"], 1.5)
        self.assertIn("已导出", app.status_var.get())
        self.assertIn(new_path, app.status_var.get())
        self.assertEqual(app.flow_path, new_path)
        self.assertEqual(app.config["ui"]["last_file"], new_path)

        # 无 flow 导出提示
        app2 = self.make_app()
        with mock.patch("ui.messagebox.showwarning") as showwarning:
            self.assertFalse(app2.save_file())
            showwarning.assert_called_once()
            self.assertEqual(showwarning.call_args[0][0], "无法导出")
            self.assertIn("还没有可导出的动作流", showwarning.call_args[0][1])

        # 导出对话框取消
        app.flow_path = None
        with mock.patch("ui.filedialog.asksaveasfilename", return_value="") as asksave:
            self.assertFalse(app.save_file())
            self.assertEqual(asksave.call_args[1]["title"], "导出动作流")
            filetypes = asksave.call_args[1]["filetypes"]
            self.assertIn(("动作流文件", "*.macro.json"), filetypes)
            self.assertIn(("JSON 文件", "*.json"), filetypes)
        with mock.patch(
            "ui.filedialog.asksaveasfilename",
            return_value=os.path.join(self.temp_dir, "dialog_saved.macro.json"),
        ):
            self.assertTrue(app.save_file())

        # 导出失败
        app.flow = {"format": "bad", "version": 1, "steps": []}
        fail_path = os.path.join(self.temp_dir, "fail.macro.json")
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(app.save_file(fail_path))
            showerror.assert_called_once()
            self.assertEqual(showerror.call_args[0][0], "导出失败")
            self.assertIn("格式标识", showerror.call_args[0][1])

    def test_open_invalid_flow_does_not_change_current(self):
        app = self.make_app()
        existing = make_flow([{"type": "sleep", "ms": 5}], name="existing")
        app.flow = existing
        path = os.path.join(self.temp_dir, "invalid_step.macro.json")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(
                '{"format": "macro-flow", "version": 1, "steps": [{"type": "sleep", "ms": -1}]}'
            )
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertFalse(app.open_file(path))
            showerror.assert_called_once()
            self.assertIn("第 1 步", showerror.call_args[0][1])
        self.assertEqual(app.flow, existing)
        self.assertIsNone(app.flow_path)

    # ---------- 5. 回放 ----------
    def test_playback_completed(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 80}])
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertTrue(app.start_playback(flow=flow))
            self.assertTrue(app.playing)
            self.assertEqual(app.play_button.cget("text"), "停止回放")
            self.assertEqual(str(app.record_button["state"]), "disabled")
            reached = pump(app.root, timeout=5.0, predicate=lambda: not app.playing)
            self.assertTrue(reached, "回放未在 5 秒内结束")
            self.assertIn("回放完成", app.status_var.get())
            self.assertIn("毫秒", app.status_var.get())
            self.assertEqual(app.play_button.cget("text"), "回放")
            self.assertEqual(str(app.record_button["state"]), "normal")
            showerror.assert_not_called()
        self.assertTrue(os.path.exists(self.log_path))

    def test_playback_failed_wait_region(self):
        import tkinter as tk

        app = self.make_app()
        window = tk.Toplevel(app.root)
        try:
            window.geometry("80x60+520+360")
            window.configure(bg="#101010")
            window.update()
            time.sleep(0.25)
            app.root.update()
            region = {
                "x": int(window.winfo_rootx()) + 10,
                "y": int(window.winfo_rooty()) + 10,
                "w": 40,
                "h": 20,
            }
            baseline = [["#2F6FEB"] * 5 for _ in range(5)]
            step = model.make_wait_region_step(region, baseline, mode="match")
            step["timeout_ms"] = 120
            step["poll_ms"] = 10
            step["stable_hits"] = 1
            step["on_timeout"] = "fail"
            flow = make_flow([step])
            with mock.patch("ui.messagebox.showerror") as showerror:
                self.assertTrue(app.start_playback(flow=flow))
                reached = pump(app.root, timeout=5.0, predicate=lambda: not app.playing)
                self.assertTrue(reached, "失败流程回放未返回")
                pump(app.root, 0.1)
                showerror.assert_called_once()
                self.assertEqual(showerror.call_args[0][0], "回放失败")
                self.assertIn("回放失败", app.status_var.get())
                self.assertFalse(app.playing)
        finally:
            try:
                window.destroy()
            except Exception:
                pass

    def test_playback_stop(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 2000}])
        self.assertTrue(app.start_playback(flow=flow))
        pump(app.root, 0.1)
        self.assertTrue(app.playing)
        app.stop_playback()
        reached = pump(app.root, timeout=0.5, predicate=lambda: not app.playing)
        self.assertTrue(reached, "停止回放未在 500ms 内生效")
        self.assertEqual(app.status_var.get(), "已停止")
        self.assertFalse(app.playing)
        self.assertIsNone(app.stop_event)
        self.assertEqual(str(app.open_button["state"]), "normal")

    def test_playback_resolution_mismatch(self):
        app = self.make_app()
        current_w, current_h = winapi.get_screen_size()
        other_w = current_w + 100 if current_w < 1000 else current_w - 100
        flow = make_flow([{"type": "sleep", "ms": 10}], screen=(other_w, current_h))
        with mock.patch("ui.messagebox.askokcancel", return_value=False) as ask:
            self.assertFalse(app.start_playback(flow=flow))
            ask.assert_called_once()
            self.assertEqual(ask.call_args[0][0], "分辨率不一致")
            self.assertIn("%dx%d" % (current_w, current_h), ask.call_args[0][1])
            self.assertIn("%dx%d" % (other_w, current_h), ask.call_args[0][1])
            self.assertFalse(app.playing)
        with mock.patch("ui.messagebox.askokcancel", return_value=True) as ask:
            self.assertTrue(app.start_playback(flow=flow))
            self.assertTrue(pump(app.root, timeout=5.0, predicate=lambda: not app.playing))
            ask.assert_called_once()
            self.assertIn("回放完成", app.status_var.get())

    def test_playback_without_steps(self):
        app = self.make_app()
        with mock.patch("ui.messagebox.showwarning") as showwarning:
            self.assertFalse(app.start_playback(flow=make_flow([])))
            showwarning.assert_called_once()
            self.assertEqual(showwarning.call_args[0][0], "无法回放")
            self.assertFalse(app.start_playback())
            self.assertEqual(showwarning.call_count, 2)
            self.assertFalse(app.playing)
            self.assertEqual(app.play_button.cget("text"), "回放")

    # ---------- 5b. 回放前倒计时 ----------
    def test_playback_countdown_zero_starts_immediately(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 20}])
        self.assertTrue(app.start_playback(flow=flow))
        self.assertFalse(app._counting_down)
        self.assertIsNone(app._countdown_job)
        self.assertIsNotNone(app.player_thread)
        self.assertEqual(app.state_var.get(), "回放中")
        self.assertTrue(pump(app.root, timeout=5.0, predicate=lambda: not app.playing))
        self.assertIn("回放完成", app.status_var.get())

    def test_playback_countdown_then_start(self):
        app = self.make_app()
        app.config["playback"]["countdown_ms"] = "300"
        flow = make_flow([{"type": "sleep", "ms": 20}])
        with self.patch_esc_watcher():
            self.assertTrue(app.start_playback(flow=flow))
            self.assertTrue(app.playing)
            self.assertTrue(app._counting_down)
            self.assertIsNone(app.player_thread)
            self.assertEqual(app.state_var.get(), "即将回放")
            self.assertIn("回放将在", app.status_var.get())
            self.assertIn("连按两次 Esc", app.status_var.get())
            self.assertEqual(app.play_button.cget("text"), "停止回放")
            self.assertEqual(str(app.record_button["state"]), "disabled")
            reached = pump(app.root, timeout=5.0, predicate=lambda: not app.playing)
            self.assertTrue(reached, "倒计时回放未在 5 秒内结束")
        self.assertFalse(app._counting_down)
        self.assertIsNone(app._countdown_job)
        self.assertIn("回放完成", app.status_var.get())
        self.assertEqual(app.state_var.get(), "已完成")

    def test_playback_countdown_cancel(self):
        app = self.make_app()
        app.config["playback"]["countdown_ms"] = "3000"
        finished = []
        flow = make_flow([{"type": "sleep", "ms": 20}])
        with self.patch_esc_watcher():
            self.assertTrue(app.start_playback(flow=flow, on_finished=finished.append))
            self.assertTrue(app._counting_down)
            app.stop_playback()
        self.assertFalse(app.playing)
        self.assertFalse(app._counting_down)
        self.assertIsNone(app.stop_event)
        self.assertIsNone(app.player_thread)
        self.assertEqual(app.status_var.get(), "已取消回放")
        self.assertEqual(app.state_var.get(), "就绪")
        self.assertEqual(str(app.play_button["state"]), "normal")
        self.assertEqual(str(app.play_button.cget("text")), "回放")
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0].status, "aborted")
        self.assertEqual(finished[0].executed_loops, 0)
        self.assertEqual(finished[0].total_steps, 1)
        # 取消后不会再开播
        pump(app.root, 0.5)
        self.assertFalse(app.playing)
        self.assertIsNone(app.player_thread)
        self.assertEqual(len(finished), 1)
        log_text = self.read_log()
        self.assertIn("回放倒计时 3000 毫秒", log_text)
        self.assertIn("回放倒计时被取消", log_text)

    def test_playback_countdown_cancel_restores_hidden_window(self):
        app = self.make_app()
        app.config["playback"]["countdown_ms"] = "3000"
        finished = []
        flow = make_flow([{"type": "sleep", "ms": 20}])
        with self.patch_esc_watcher():
            self.assertTrue(
                app.start_playback(
                    flow=flow, hide_main=True, on_finished=finished.append
                )
            )
            self.assertTrue(app._main_hidden_for_playback)
            app.stop_playback()
        app.root.update()
        self.assertFalse(app._main_hidden_for_playback)
        self.assertEqual(app.root.state(), "normal")
        self.assertEqual(len(finished), 1)

    # ---------- 5b2. 任务栏标题读秒 ----------
    def test_recording_title_shows_elapsed_clock(self):
        with mock.patch("ui.Recorder", FakeRecorder):
            app = self.make_app()
            self.assertEqual(app.root.title(), "tiny+")
            self.assertTrue(app.start_recording())
            app._record_started_at = time.monotonic() - 65.2
            reached = pump(
                app.root,
                timeout=1.0,
                predicate=lambda: app.root.title() == "tiny+ · 录制 01:05",
            )
            self.assertTrue(reached, "录制标题未读秒：%s" % app.root.title())
            app.stop_recording()
        self.assertEqual(app.root.title(), "tiny+")
        self.assertEqual(app._title_phase, "idle")

    def test_playback_title_shows_loop_and_clock(self):
        app = self.make_app()
        flow = make_flow(
            [{"type": "sleep", "ms": 500}],
            settings={"speed": 1.0, "loops": 2, "loop_interval_ms": 0},
        )
        self.assertTrue(app.start_playback(flow=flow))
        app._playback_started_at = time.monotonic() - 65.2
        reached = pump(
            app.root,
            timeout=1.0,
            predicate=lambda: app.root.title() == "tiny+ · 回放 1/2 01:05",
        )
        self.assertTrue(reached, "回放标题未显示轮数与读秒：%s" % app.root.title())
        self.assertTrue(pump(app.root, timeout=5.0, predicate=lambda: not app.playing))
        self.assertEqual(app.root.title(), "tiny+")

    def test_playback_title_shows_infinite_loop(self):
        app = self.make_app()
        flow = make_flow(
            [{"type": "sleep", "ms": 1000}],
            settings={"speed": 1.0, "loops": 0, "loop_interval_ms": 0},
        )
        self.assertTrue(app.start_playback(flow=flow))
        reached = pump(
            app.root,
            timeout=1.0,
            predicate=lambda: app.root.title().startswith("tiny+ · 回放 第 1 轮 "),
        )
        self.assertTrue(reached, "无限循环标题不正确：%s" % app.root.title())
        app.stop_playback()
        self.assertTrue(pump(app.root, timeout=5.0, predicate=lambda: not app.playing))
        self.assertEqual(app.root.title(), "tiny+")

    def test_countdown_title_shows_remaining_seconds(self):
        app = self.make_app()
        app.config["playback"]["countdown_ms"] = "3000"
        flow = make_flow([{"type": "sleep", "ms": 20}])
        with self.patch_esc_watcher():
            self.assertTrue(app.start_playback(flow=flow))
            self.assertEqual(app.root.title(), "tiny+ · 即将回放 3 秒")
            reached = pump(
                app.root,
                timeout=1.8,
                predicate=lambda: app.root.title() == "tiny+ · 即将回放 2 秒",
            )
            self.assertTrue(reached, "倒计时标题未更新：%s" % app.root.title())
            app.stop_playback()
        self.assertEqual(app.root.title(), "tiny+")

    def test_play_done_restores_window_and_calls_finished_on_error(self):
        app = self.make_app()
        app._main_hidden_for_playback = True
        app._title_phase = "play"
        finished = []
        result = player.PlayResult(status="aborted", executed_loops=0, total_steps=1)
        with mock.patch.object(app, "_set_busy_state", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                app._on_play_done(result, True, finished.append)
        self.assertFalse(app._main_hidden_for_playback)
        self.assertEqual(app.root.title(), "tiny+")
        self.assertEqual(len(finished), 1)
        self.assertFalse(app.playing)

    def test_playback_progress_and_loop_events(self):
        app = self.make_app()
        flow = make_flow(
            [{"type": "sleep", "ms": 5}, {"type": "sleep", "ms": 5}],
            settings={"speed": 1.0, "loops": 2, "loop_interval_ms": 0},
        )
        self.assertTrue(app.start_playback(flow=flow))
        reached = pump(app.root, timeout=5.0, predicate=lambda: not app.playing)
        self.assertTrue(reached)
        self.assertEqual(app.status_var.get().startswith("回放完成"), True)
        self.assertEqual(app.progress_var.get(), "已完成 2 轮")
        self.assertEqual(int(app.progress_bar.cget("maximum")), 2)
        self.assertEqual(int(app.progress_bar.cget("value")), 2)

    # ---------- 5c. Esc 保底退出 ----------
    def test_esc_stop_event_during_playback(self):
        app = self.make_app()
        app.config["safety"]["esc_stop"] = "0"
        flow = make_flow([{"type": "sleep", "ms": 20}, {"type": "sleep", "ms": 2000}])
        self.assertTrue(app.start_playback(flow=flow))
        pump(app.root, 0.15)
        self.assertTrue(app.playing)
        # 钩子线程的真实路径：置位 stop_event 并入队
        app._on_esc_stop()
        self.assertTrue(pump(app.root, timeout=3.0, predicate=lambda: not app.playing))
        self.assertEqual(app.status_var.get(), "已紧急停止（连按两次 Esc）")
        self.assertIn("回放被 Esc 保底退出中止（第 1 步）", self.read_log())

    def test_esc_stop_before_first_step_logs_without_step(self):
        app = self.make_app()
        app.config["safety"]["esc_stop"] = "0"
        flow = make_flow([{"type": "sleep", "ms": 2000}])
        self.assertTrue(app.start_playback(flow=flow))
        app._on_esc_stop()
        # 立即在主线程处理，确保此时还没有任何步骤事件
        app._handle_esc_stop_event()
        self.assertEqual(app.status_var.get(), "已通过连按两次 Esc 紧急停止")
        self.assertTrue(pump(app.root, timeout=3.0, predicate=lambda: not app.playing))
        self.assertIn("回放被 Esc 保底退出中止（尚未执行步骤）", self.read_log())

    def test_esc_stop_event_during_countdown(self):
        app = self.make_app()
        app.config["safety"]["esc_stop"] = "0"
        app.config["playback"]["countdown_ms"] = "3000"
        finished = []
        flow = make_flow([{"type": "sleep", "ms": 20}])
        self.assertTrue(app.start_playback(flow=flow, on_finished=finished.append))
        self.assertTrue(app._counting_down)
        app._esc_stopped = True
        app._queue.put(("esc_stop",))
        pump(app.root, 0.3)
        self.assertFalse(app.playing)
        self.assertFalse(app._counting_down)
        self.assertEqual(app.status_var.get(), "已紧急停止（连按两次 Esc）")
        self.assertEqual(app.state_var.get(), "就绪")
        self.assertEqual(len(finished), 1)
        self.assertEqual(finished[0].status, "aborted")
        self.assertIn("回放倒计时被 Esc 取消", self.read_log())

    def test_on_esc_stop_sets_stop_event_and_enqueues(self):
        app = self.make_app()
        app.config["safety"]["esc_stop"] = "0"
        flow = make_flow([{"type": "sleep", "ms": 2000}])
        self.assertTrue(app.start_playback(flow=flow))
        app._on_esc_stop()
        self.assertTrue(app._esc_stopped)
        self.assertTrue(app.stop_event.is_set())
        events = []
        while True:
            try:
                events.append(app._queue.get_nowait())
            except queue.Empty:
                break
        self.assertIn(("esc_stop",), events)
        self.assertTrue(pump(app.root, timeout=3.0, predicate=lambda: not app.playing))

    def test_play_done_aborted_status_depends_on_esc_flag(self):
        app = self.make_app()
        result = player.PlayResult(
            status="aborted", executed_loops=0, total_steps=1, elapsed_ms=1.0
        )
        app._esc_stopped = True
        app._on_play_done(result, False, None)
        self.assertEqual(app.status_var.get(), "已紧急停止（连按两次 Esc）")
        app._esc_stopped = False
        app._on_play_done(result, False, None)
        self.assertEqual(app.status_var.get(), "已停止")

    def test_esc_watcher_install_failure_does_not_stop_playback(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 20}])
        with mock.patch.object(
            estop.EscStopWatcher,
            "start",
            side_effect=estop.EscStopError("安装键盘钩子失败（GetLastError=5）"),
        ):
            self.assertTrue(app.start_playback(flow=flow))
            self.assertIsNone(app.esc_watcher)
            self.assertIn("Esc 保底退出不可用", app.status_var.get())
            self.assertIn("Esc 保底退出不可用", app.hint_var.get())
            self.assertTrue(
                pump(app.root, timeout=5.0, predicate=lambda: not app.playing)
            )
        self.assertIn("回放完成", app.status_var.get())
        self.assertIn(
            "Esc 保底退出不可用：安装键盘钩子失败（GetLastError=5）", self.read_log()
        )

    def test_esc_watcher_disabled_by_config(self):
        app = self.make_app()
        app.config["safety"]["esc_stop"] = "0"
        flow = make_flow([{"type": "sleep", "ms": 20}])
        with mock.patch.object(estop.EscStopWatcher, "start") as start:
            self.assertTrue(app.start_playback(flow=flow))
            start.assert_not_called()
        self.assertIsNone(app.esc_watcher)
        self.assertIn("Esc 保底退出不可用", app.hint_var.get())
        self.assertTrue(pump(app.root, timeout=5.0, predicate=lambda: not app.playing))
        self.assertIn("回放完成", app.status_var.get())

    def test_esc_watcher_not_created_while_recording(self):
        with mock.patch("ui.Recorder", FakeRecorder):
            app = self.make_app()
            self.assertTrue(app.start_recording())
            self.assertIsNone(app.esc_watcher)
            app.stop_recording()
        self.assertIsNone(app.esc_watcher)

    def test_esc_watcher_lifecycle_with_real_hook(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 200}])
        self.assertTrue(app.start_playback(flow=flow))
        if app.esc_watcher is not None:
            self.assertTrue(app.esc_watcher.running)
        else:
            # 钩子被拦截时降级：只提示并记日志，回放照常进行
            self.assertIn("Esc 保底退出不可用", app.status_var.get())
        self.assertTrue(pump(app.root, timeout=5.0, predicate=lambda: not app.playing))
        self.assertIsNone(app.esc_watcher)
        self.assertIn("回放完成", app.status_var.get())

    def test_close_stops_esc_watcher(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 3000}])
        with mock.patch.object(estop.EscStopWatcher, "start", return_value=None), (
            mock.patch.object(estop.EscStopWatcher, "stop")
        ) as stop:
            self.assertTrue(app.start_playback(flow=flow))
            self.assertIsNotNone(app.esc_watcher)
            app.close()
            stop.assert_called_once()
        self.assertIsNone(app.esc_watcher)

    def test_step_event_status_uses_chinese_labels(self):
        app = self.make_app()
        app._queue.put(("step", 0, "click", "OK", 12.3, ""))
        reached = pump(
            app.root, timeout=1.0, predicate=lambda: "第 1 步" in app.status_var.get()
        )
        self.assertTrue(reached, app.status_var.get())
        self.assertEqual(app.status_var.get(), "回放中：第 1 步 点击（成功）")
        app._queue.put(
            ("step", 3, "wait_region", "TIMEOUT_CONTINUE", 20.0, "匹配 10/25=0.40 尝试 2")
        )
        reached = pump(
            app.root, timeout=1.0, predicate=lambda: "第 4 步" in app.status_var.get()
        )
        self.assertTrue(reached, app.status_var.get())
        self.assertEqual(
            app.status_var.get(), "回放中：第 4 步 等待区域（超时后继续）"
        )

    # ---------- 6. 热键路由 ----------
    def test_hotkey_routing(self):
        app = self.make_app()
        # 非录制状态 HK_WAIT_AT_CURSOR 不调用录制器
        app._queue.put(("hotkey", ui.HK_WAIT_AT_CURSOR))
        pump(app.root, 0.15)
        self.assertEqual(FakeRecorder.instances, [])

        with mock.patch("ui.Recorder", FakeRecorder):
            # 编辑窗口存在时 HK_RECORD / HK_PLAY 忽略
            app.editor = mock.Mock()
            app._queue.put(("hotkey", ui.HK_RECORD))
            app._queue.put(("hotkey", ui.HK_PLAY))
            pump(app.root, 0.15)
            self.assertFalse(app.recording)
            self.assertFalse(app.playing)
            app.editor = None

            # HK_RECORD 开始录制
            app._queue.put(("hotkey", ui.HK_RECORD))
            self.assertTrue(pump(app.root, timeout=1.0, predicate=lambda: app.recording))
            fake = FakeRecorder.instances[-1]
            self.assertTrue(fake.started)

            # HK_WAIT_AT_CURSOR 录制中调用一次
            app._queue.put(("hotkey", ui.HK_WAIT_AT_CURSOR))
            pump(app.root, 0.15)
            self.assertEqual(fake.insert_requests, 1)

            # HK_PLAY 录制中忽略
            app.flow = make_flow([{"type": "sleep", "ms": 100}])
            app._queue.put(("hotkey", ui.HK_PLAY))
            pump(app.root, 0.15)
            self.assertFalse(app.playing)
            self.assertTrue(app.recording)

            # HK_RECORD 再次触发停止录制
            app._queue.put(("hotkey", ui.HK_RECORD))
            self.assertTrue(pump(app.root, timeout=1.0, predicate=lambda: not app.recording))
            self.assertEqual(fake.insert_requests, 1)
            self.assertIn("录制完成", app.status_var.get())

            # HK_PLAY 启动回放，再触发一次停止
            app.flow = make_flow([{"type": "sleep", "ms": 2000}])
            app._queue.put(("hotkey", ui.HK_PLAY))
            self.assertTrue(pump(app.root, timeout=1.0, predicate=lambda: app.playing))
            app._queue.put(("hotkey", ui.HK_PLAY))
            self.assertTrue(pump(app.root, timeout=1.0, predicate=lambda: not app.playing))
            self.assertEqual(app.status_var.get(), "已停止")
            self.assertEqual(fake.insert_requests, 1)

    # ---------- 7. 真实 HotkeyManager 集成 ----------
    def test_real_hotkey_manager(self):
        app = self.make_app(start_hotkeys=True)
        try:
            app.root.update()
            self.assertIsNotNone(app.hotkeys)
            self.assertEqual(
                app.hotkeys.failed,
                [],
                "热键注册失败：%r" % (app.hotkeys.failed,),
            )
            thread = app.hotkeys._thread
            self.assertIsNotNone(thread)
            app.close()
            self.assertFalse(thread.is_alive(), "热键线程未退出")
        finally:
            app.close()

    # ---------- 8. 编辑衔接与关闭清理 ----------
    def test_close_destroys_editor_mock(self):
        app = self.make_app()
        fake_editor = mock.Mock()
        app.editor = fake_editor
        app.close()
        fake_editor.destroy.assert_called_once()

    def test_close_stops_recording_and_playback(self):
        with mock.patch("ui.Recorder", FakeRecorder):
            app = self.make_app()
            self.assertTrue(app.start_recording())
            fake = FakeRecorder.instances[-1]
            app.close()
            self.assertTrue(fake.stopped)
            self.assertFalse(app.recording)

        app2 = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 3000}])
        self.assertTrue(app2.start_playback(flow=flow))
        pump(app2.root, 0.1)
        started = time.time()
        app2.close()
        self.assertLess(time.time() - started, 2.5)
        self.assertFalse(app2.playing)


    # ---------- 9. 主题、字号、置顶与窗口记忆 ----------
    def test_new_widgets_exist(self):
        app = self.make_app()
        app.root.update()
        self.assertEqual(app.state_var.get(), "就绪")
        self.assertEqual(app.progress_var.get(), "")
        self.assertTrue(app.hint_var.get().startswith("就绪 · "))
        self.assertIn("Ctrl+Alt+F9 录制", app.hint_var.get())
        self.assertIn("Ctrl+Alt+F10 回放", app.hint_var.get())
        self.assertEqual(app.theme_button.cget("text"), "主题：浅色")
        self.assertEqual(app.font_scale_var.get(), "100%")
        self.assertFalse(bool(app.topmost_var.get()))
        self.assertIsNotNone(app.progress_bar)
        self.assertIsNotNone(app.topmost_checkbutton)
        self.assertIsNotNone(app.font_scale_combo)
        self.assertIsNone(app.esc_watcher)

    def test_theme_switch_persists(self):
        app = self.make_app()
        app.root.update()
        app.theme_button.invoke()
        app.root.update()
        self.assertEqual(app.config["ui"]["theme"], "dark")
        self.assertEqual(model.load_config(self.config_path)["ui"]["theme"], "dark")
        self.assertEqual(app.theme_button.cget("text"), "主题：深色")
        self.assertIn("已切换到深色主题", app.status_var.get())

        app.theme_button.invoke()
        app.root.update()
        self.assertEqual(app.config["ui"]["theme"], "light")
        self.assertEqual(model.load_config(self.config_path)["ui"]["theme"], "light")
        self.assertEqual(app.theme_button.cget("text"), "主题：浅色")
        self.assertIn("已切换到浅色主题", app.status_var.get())

    def test_font_scale_change_persists(self):
        app = self.make_app()
        app.root.update()
        app.font_scale_var.set("125%")
        app.root.update()
        self.assertEqual(app.config["ui"]["font_scale"], "1.25")
        self.assertEqual(model.load_config(self.config_path)["ui"]["font_scale"], "1.25")
        self.assertIn("125%", app.status_var.get())
        self.assertEqual(str(app.font_scale_combo["state"]), "readonly")

        app.font_scale_var.set("150%")
        app.root.update()
        self.assertEqual(app.config["ui"]["font_scale"], "1.5")

    def test_topmost_toggle(self):
        app = self.make_app()
        app.root.update()
        app.topmost_var.set(True)
        app.root.update()
        self.assertEqual(app.config["ui"]["always_on_top"], "1")
        self.assertEqual(model.load_config(self.config_path)["ui"]["always_on_top"], "1")
        self.assertIn("窗口已置顶", app.status_var.get())
        try:
            value = bool(app.root.attributes("-topmost"))
        except Exception:
            value = None
        if value is not None:
            self.assertTrue(value)

        app.topmost_var.set(False)
        app.root.update()
        self.assertEqual(app.config["ui"]["always_on_top"], "0")
        self.assertIn("窗口已取消置顶", app.status_var.get())

    def test_window_geometry_memory(self):
        app = self.make_app()
        app.root.update()
        geometry = app.root.geometry()
        app.close()
        persisted = model.load_config(self.config_path)
        self.assertEqual(persisted["ui"]["window_geometry"], geometry)

        # 记忆的合法几何串在下次启动时生效（尺寸不小于内容所需）
        config = model.load_config(self.config_path)
        config["ui"]["window_geometry"] = "700x420+30+40"
        model.save_config(config, self.config_path)
        app2 = self.make_app()
        app2.root.update()
        applied = app2.root.geometry()
        self.assertIn("+30+40", applied)
        width, height = [int(value) for value in applied.split("+")[0].split("x")]
        self.assertGreaterEqual(width, 700)
        self.assertGreaterEqual(height, 420)

        # 非法或过小的几何串退回默认尺寸
        config["ui"]["window_geometry"] = "10x10+0+0"
        model.save_config(config, self.config_path)
        app3 = self.make_app()
        app3.root.update()
        width3, height3 = [
            int(value) for value in app3.root.geometry().split("+")[0].split("x")
        ]
        self.assertGreaterEqual(width3, 640)
        self.assertGreaterEqual(height3, 380)

        config["ui"]["window_geometry"] = "garbage"
        model.save_config(config, self.config_path)
        app4 = self.make_app()
        app4.root.update()
        self.assertGreaterEqual(app4.root.winfo_width(), 640)

    def test_window_grows_for_large_font_scale(self):
        config = model.load_config(self.config_path)
        config["ui"]["font_scale"] = "1.5"
        model.save_config(config, self.config_path)
        app = self.make_app()
        app.root.update()
        # 150% 字号下窗口不小于内容所需，控件不会被裁切
        self.assertGreaterEqual(app.root.winfo_width(), int(app.root.winfo_reqwidth()))
        self.assertGreaterEqual(
            app.root.winfo_height(), int(app.root.winfo_reqheight())
        )
        # 调回 100% 后回到默认尺寸
        app.font_scale_var.set("100%")
        app.root.update()
        self.assertEqual(int(app.root.winfo_width()), 640)
        self.assertEqual(int(app.root.winfo_height()), 380)


    def test_playback_stopped_status(self):
        app = self.make_app()
        flow = make_flow(
            [{"type": "sleep", "ms": 1}, {"type": "stop_playback"}],
            settings={"speed": 1.0, "loops": 0, "loop_interval_ms": 0},
        )
        with mock.patch("ui.messagebox.showerror") as showerror:
            self.assertTrue(app.start_playback(flow=flow))
            reached = pump(app.root, timeout=5.0, predicate=lambda: not app.playing)
            self.assertTrue(reached, "终止回放流程未返回")
            pump(app.root, 0.1)
            showerror.assert_not_called()
        self.assertIn("回放已终止", app.status_var.get())
        self.assertIn("0 轮", app.status_var.get())
        self.assertEqual(app.state_var.get(), "已完成")
        self.assertEqual(app.progress_var.get(), "已终止于第 2 步")
        self.assertEqual(app.play_button.cget("text"), "回放")

    def test_playback_passes_base_dir_from_flow_path(self):
        app = self.make_app()
        flow = make_flow([{"type": "sleep", "ms": 10}])
        flow_dir = os.path.join(self.temp_dir, "flows")
        os.makedirs(flow_dir, exist_ok=True)
        flow_path = os.path.join(flow_dir, "a.macro.json")
        model.save_flow(flow_path, flow)
        app.flow = copy.deepcopy(flow)
        app.flow_path = flow_path
        captured = {}

        def fake_play_flow(playback_flow, stop_event, **kwargs):
            captured["base_dir"] = kwargs.get("base_dir")
            captured["kwargs"] = kwargs
            return player.PlayResult(
                status="completed",
                executed_loops=1,
                total_steps=1,
                elapsed_ms=1.0,
            )

        with mock.patch("ui.player.play_flow", side_effect=fake_play_flow):
            self.assertTrue(app.start_playback(flow=flow))
            reached = pump(app.root, timeout=3.0, predicate=lambda: not app.playing)
            self.assertTrue(reached)
        self.assertEqual(captured["base_dir"], flow_dir)
        self.assertIn("logger", captured["kwargs"])
        self.assertTrue(callable(captured["kwargs"].get("on_step")))
        self.assertTrue(callable(captured["kwargs"].get("on_loop")))

        captured.clear()
        app.flow_path = None
        with mock.patch("ui.player.play_flow", side_effect=fake_play_flow):
            self.assertTrue(app.start_playback(flow=flow))
            reached = pump(app.root, timeout=3.0, predicate=lambda: not app.playing)
            self.assertTrue(reached)
        self.assertIsNone(captured["base_dir"])

    def test_root_focus_restores_modal_editor_and_cleans_stale_help(self):
        app = self.make_app()
        app.flow = make_flow([{"type": "sleep", "ms": 10}])
        editor = app.open_editor()
        app.root.update()
        editor.withdraw()
        app.root.update()
        app._on_root_focus()
        reached = pump(
            app.root, timeout=1.0, predicate=lambda: editor.state() == "normal"
        )
        self.assertTrue(reached, "主窗口获得焦点后未恢复编辑窗口")
        app.root.update()
        self.assertEqual(str(editor.grab_current()), str(editor))
        editor.cancel()
        app.root.update()
        self.assertIsNone(app.editor)

        help_window = app.open_help()
        self.assertIsNotNone(help_window)
        help_window.destroy()
        app.root.update()
        reopened = app.open_help()
        self.assertIsNotNone(reopened)
        self.assertIsNot(reopened, help_window)
        reopened.close()
        app.root.update()
        self.assertIsNone(app.help_window)


if __name__ == "__main__":
    unittest.main()
