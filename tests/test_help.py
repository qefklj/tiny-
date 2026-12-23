# -*- coding: utf-8 -*-
"""appmeta / help_content / 帮助窗口（HelpWindow）的测试。"""
import os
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

import appmeta  # noqa: E402
import help_content  # noqa: E402
import model  # noqa: E402
import ui  # noqa: E402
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


def make_flow(steps):
    flow = model.new_flow("help_test", winapi.get_screen_size())
    flow["steps"] = list(steps)
    return flow


FIXTURE_MANUAL_TEXT = (
    "# tiny+ 使用说明（v0.2）\n"
    "\n"
    "## 等待区域\n"
    "\n"
    "录制中按 `Shift+Ctrl+Alt+C` 可插入一条等待区域条件。\n"
    "\n"
    "```ini\n"
    "[hotkeys]\n"
    "wait_at_cursor = Shift+Ctrl+Alt+C\n"
    "```\n"
)


def load_real_manual_or_none():
    """真实 Windows 下可读；Docker 的 Wine 未设 UTF-8 locale 时中文文件名不可读。"""
    try:
        return help_content.load_manual_text()
    except help_content.HelpContentError:
        return None


def write_fixture_manual(directory):
    path = os.path.join(directory, "manual.md")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(FIXTURE_MANUAL_TEXT)
    return path


class FakeRecorder:
    instances = []

    def __init__(self, config):
        self.config = config
        self.started = False
        self.last_error = None
        FakeRecorder.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        return []

    def get_steps(self):
        return []

    def request_insert_wait_at_cursor(self):
        pass


class TestAppMeta(unittest.TestCase):
    def test_names_and_titles(self):
        self.assertEqual(appmeta.APP_NAME, "tiny+")
        self.assertEqual(appmeta.APP_VERSION, "0.5.1")
        self.assertEqual(appmeta.window_title(), "tiny+")
        self.assertEqual(appmeta.help_title(), "tiny+ 使用说明（v0.5.1）")
        self.assertEqual(appmeta.help_title(), "%s 使用说明（v%s）" % ("tiny+", "0.5.1"))


class TestManualContent(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.mkdtemp(prefix="macro_help_content_")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_manual_path_dev_points_to_source_manual(self):
        path = help_content.manual_path()
        self.assertTrue(os.path.isabs(path))
        self.assertEqual(os.path.basename(path), "宏工具使用说明书-草稿.md")
        self.assertTrue(os.path.isdir(os.path.dirname(path)), path)

    def test_load_manual_text_non_empty_and_matches_file(self):
        text = load_real_manual_or_none()
        if text is None:
            self.skipTest(
                "Wine 未设置 UTF-8 locale（CP_ASCII 无法打开中文文件名），"
                "真实说明书内容断言在 Windows 环境执行"
            )
        self.assertTrue(text.strip())
        self.assertIn("等待区域", text)
        self.assertIn("Shift+Ctrl+Alt+C", text)
        with open(help_content.manual_path(), "r", encoding="utf-8-sig") as handle:
            self.assertEqual(text, handle.read())

    def test_load_manual_text_ascii_manual_fixture(self):
        path = write_fixture_manual(self.temp_dir)
        with mock.patch.object(help_content, "manual_path", return_value=path):
            text = help_content.load_manual_text()
        self.assertEqual(text, FIXTURE_MANUAL_TEXT)
        self.assertTrue(text.strip())
        self.assertIn("等待区域", text)
        self.assertIn("Shift+Ctrl+Alt+C", text)

    def test_load_manual_text_missing_raises_help_content_error(self):
        missing = os.path.join(self.temp_dir, "missing.md")
        with mock.patch.object(help_content, "manual_path", return_value=missing):
            with self.assertRaises(help_content.HelpContentError) as ctx:
                help_content.load_manual_text()
            self.assertIn("使用说明", str(ctx.exception))

    def test_manual_path_frozen_uses_meipass(self):
        manual = os.path.join(self.temp_dir, "manual.md")
        with open(manual, "w", encoding="utf-8") as handle:
            handle.write("# tiny+ 使用说明（v0.2）\n\n内容\n")
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "_MEIPASS", self.temp_dir, create=True
        ):
            self.assertEqual(help_content.manual_path(), manual)
            self.assertEqual(
                help_content.load_manual_text(), "# tiny+ 使用说明（v0.2）\n\n内容\n"
            )

    def test_manual_path_frozen_without_meipass_uses_executable_dir(self):
        with mock.patch.object(sys, "frozen", True, create=True), mock.patch.object(
            sys, "_MEIPASS", None, create=True
        ), mock.patch.object(
            sys, "executable", os.path.join(self.temp_dir, "tiny+.exe")
        ):
            self.assertEqual(
                help_content.manual_path(), os.path.join(self.temp_dir, "manual.md")
            )

    def test_parse_manual_blocks(self):
        text = "\n".join(
            [
                "# 一级 **标题**",
                "",
                "## 二级标题",
                "### 三级标题",
                "正文含 **粗体** 文字",
                "```",
                "line1",
                "**原样**",
                "line2",
                "```",
                "末尾普通行",
            ]
        )
        blocks = help_content.parse_manual_blocks(text)
        self.assertEqual(
            blocks,
            [
                ("h1", "一级 标题"),
                ("text", ""),
                ("h2", "二级标题"),
                ("h3", "三级标题"),
                ("text", "正文含 粗体 文字"),
                ("code", "line1"),
                ("code", "**原样**"),
                ("code", "line2"),
                ("text", "末尾普通行"),
            ],
        )
        kinds = {kind for kind, _ in blocks}
        self.assertTrue(kinds.issubset({"h1", "h2", "h3", "code", "text"}))

    def test_parse_real_manual(self):
        text = load_real_manual_or_none()
        if text is None:
            self.skipTest(
                "Wine 未设置 UTF-8 locale（CP_ASCII 无法打开中文文件名），"
                "真实说明书解析断言在 Windows 环境执行"
            )
        blocks = help_content.parse_manual_blocks(text)
        self.assertTrue(blocks)
        for kind, _ in blocks:
            self.assertIn(kind, ("h1", "h2", "h3", "code", "text"))
        self.assertTrue(any(kind == "h1" for kind, _ in blocks))
        self.assertTrue(any(kind == "h2" for kind, _ in blocks))
        self.assertTrue(any(kind == "code" for kind, _ in blocks))
        joined = "\n".join(block_text for _, block_text in blocks)
        self.assertNotIn("**", joined)

    def test_parse_fixture_manual(self):
        blocks = help_content.parse_manual_blocks(FIXTURE_MANUAL_TEXT)
        self.assertEqual(blocks[0], ("h1", "tiny+ 使用说明（v0.2）"))
        self.assertTrue(any(kind == "h2" for kind, _ in blocks))
        self.assertTrue(any(kind == "code" for kind, _ in blocks))
        joined = "\n".join(block_text for _, block_text in blocks)
        self.assertNotIn("**", joined)
        self.assertIn("等待区域", joined)
        self.assertIn("Shift+Ctrl+Alt+C", joined)


class HelpWindowTestBase(unittest.TestCase):
    def setUp(self):
        winapi.set_dpi_aware()
        FakeRecorder.instances = []
        self.temp_dir = tempfile.mkdtemp(prefix="macro_help_window_")
        self.manual_patch = None
        if load_real_manual_or_none() is None:
            # Wine CP_ASCII 环境读不到中文文件名：用 ASCII 临时说明书验证窗口加载与显示
            fixture_path = write_fixture_manual(self.temp_dir)
            self.manual_patch = mock.patch.object(
                help_content, "manual_path", return_value=fixture_path
            )
            self.manual_patch.start()
        self.config_path = os.path.join(self.temp_dir, "macro.ini")
        self.log_path = os.path.join(self.temp_dir, "macro.log")
        model.save_config({}, self.config_path)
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
        if self.manual_patch is not None:
            self.manual_patch.stop()
            self.manual_patch = None
        time.sleep(0.05)
        shutil.rmtree(self.temp_dir, ignore_errors=True)


class TestHelpWindow(HelpWindowTestBase):
    def test_help_button_opens_window_with_manual_content(self):
        app = self.app
        self.assertEqual(app.help_button.cget("text"), "帮助")
        self.assertEqual(str(app.help_button["state"]), "normal")
        self.assertIsNone(app.help_window)

        app.help_button.invoke()
        app.root.update()
        window = app.help_window
        self.assertIsNotNone(window)
        self.assertIsInstance(window, ui.HelpWindow)
        self.assertEqual(window.title(), appmeta.help_title())
        self.assertEqual(window.title(), "tiny+ 使用说明（v0.5.1）")
        self.assertEqual(str(window.text["state"]), "disabled")
        self.assertEqual(window.close_button.cget("text"), "关闭")
        content = window.text.get("1.0", "end")
        self.assertIn("等待区域", content)
        self.assertIn("Shift+Ctrl+Alt+C", content)
        self.assertIn("使用说明", content)
        self.assertNotIn("**", content)

        # 再次打开返回同一窗口
        self.assertIs(app.open_help(), window)

        # 关闭按钮清空引用
        window.close_button.invoke()
        app.root.update()
        self.assertIsNone(app.help_window)

    def test_open_help_direct_and_escape_close(self):
        app = self.app
        first = app.open_help()
        self.assertIsNotNone(first)
        self.assertIs(app.help_window, first)
        self.assertIs(app.open_help(), first)
        # Esc 绑定关闭
        first.event_generate("<Escape>")
        app.root.update()
        self.assertIsNone(app.help_window)
        # 关闭后可再次打开
        second = app.open_help()
        self.assertIsNotNone(second)
        self.assertIsNot(second, first)
        second.close()
        app.root.update()
        self.assertIsNone(app.help_window)

    def test_f1_opens_help(self):
        app = self.app
        app.root.update()
        app.root.focus_force()
        app.root.update()
        app.root.event_generate("<F1>")
        app.root.update()
        self.assertIsNotNone(app.help_window)
        self.assertEqual(app.help_window.title(), appmeta.help_title())
        app.help_window.close()
        app.root.update()
        self.assertIsNone(app.help_window)

    def test_help_window_load_failure_does_not_crash(self):
        app = self.app
        missing = os.path.join(self.temp_dir, "missing.md")
        with mock.patch("help_content.manual_path", return_value=missing):
            window = app.open_help()
            self.assertIsNotNone(window)
            content = window.text.get("1.0", "end")
            self.assertIn("无法加载使用说明：", content)
            self.assertEqual(str(window.text["state"]), "disabled")
            window.close()
            app.root.update()
        self.assertIsNone(app.help_window)

    def test_help_button_disabled_while_recording_or_playing(self):
        app = self.app
        with mock.patch("ui.Recorder", FakeRecorder):
            self.assertTrue(app.start_recording())
            self.assertEqual(str(app.help_button["state"]), "disabled")
            self.assertIsNone(app.open_help())
            app.stop_recording()
            self.assertEqual(str(app.help_button["state"]), "normal")

        flow = make_flow([{"type": "sleep", "ms": 2000}])
        self.assertTrue(app.start_playback(flow=flow))
        self.assertEqual(str(app.help_button["state"]), "disabled")
        self.assertIsNone(app.open_help())
        app.stop_playback()
        self.assertTrue(pump(app.root, timeout=2.0, predicate=lambda: not app.playing))
        self.assertEqual(str(app.help_button["state"]), "normal")

    def test_help_window_ignores_hotkeys_and_blocks_other_windows(self):
        app = self.app
        app.flow = make_flow([{"type": "sleep", "ms": 10}])
        window = app.open_help()
        self.assertIsNotNone(window)
        with mock.patch("ui.Recorder", FakeRecorder):
            app._route_hotkey(ui.HK_RECORD)
            self.assertFalse(app.recording)
            self.assertEqual(FakeRecorder.instances, [])
            app._route_hotkey(ui.HK_PLAY)
            self.assertFalse(app.playing)
            self.assertFalse(app.start_recording())
            self.assertFalse(app.start_playback())
            self.assertEqual(FakeRecorder.instances, [])
        self.assertIsNone(app.open_editor())
        self.assertIsNone(app.editor)
        window.close()
        app.root.update()
        self.assertIsNone(app.help_window)
        # 关闭帮助后热键恢复可用
        with mock.patch("ui.Recorder", FakeRecorder):
            app._route_hotkey(ui.HK_RECORD)
            self.assertTrue(pump(app.root, timeout=1.0, predicate=lambda: app.recording))
            app.stop_recording()

    def test_help_not_opened_when_editor_exists(self):
        app = self.app
        editor = app.open_editor()
        self.assertIsNotNone(editor)
        try:
            self.assertIsNone(app.open_help())
            self.assertIsNone(app.help_window)
            app.editor = None
            editor.destroy()
        finally:
            try:
                editor.destroy()
            except Exception:
                pass

    def test_help_window_releases_grab_when_hidden_and_restores(self):
        app = self.app
        window = app.open_help()
        app.root.update()
        self.assertEqual(str(window.grab_current()), str(window))
        window.withdraw()
        app.root.update()
        self.assertIsNone(app.root.grab_current())
        window.deiconify()
        app.root.update()
        self.assertEqual(str(window.grab_current()), str(window))
        # 隐藏后再次点“帮助”复用已有窗口并恢复显示与 grab
        window.withdraw()
        app.root.update()
        restored = app.open_help()
        self.assertIs(restored, window)
        app.root.update()
        self.assertEqual(window.state(), "normal")
        self.assertEqual(str(window.grab_current()), str(window))
        # 主窗口获得焦点后延迟恢复活动模态子窗口
        window.withdraw()
        app.root.update()
        app._on_root_focus()
        reached = pump(
            app.root,
            timeout=1.0,
            predicate=lambda: window.state() == "normal",
        )
        self.assertTrue(reached, "主窗口获得焦点后未恢复帮助窗口")
        app.root.update()
        self.assertEqual(str(window.grab_current()), str(window))
        window.close()
        app.root.update()
        self.assertIsNone(app.help_window)

    def test_open_help_cleans_stale_reference(self):
        app = self.app
        window = app.open_help()
        self.assertIsNotNone(window)
        window.destroy()
        app.root.update()
        self.assertIs(app.help_window, window)
        reopened = app.open_help()
        self.assertIsNotNone(reopened)
        self.assertIsNot(reopened, window)
        self.assertIs(app.help_window, reopened)
        reopened.close()
        app.root.update()
        self.assertIsNone(app.help_window)

    def test_close_destroys_help_window(self):
        app = self.app
        window = app.open_help()
        self.assertIsNotNone(window)
        app.close()
        self.assertIsNone(app.help_window)
        try:
            exists = bool(window.winfo_exists())
        except Exception:
            exists = False
        self.assertFalse(exists)


if __name__ == "__main__":
    unittest.main()
