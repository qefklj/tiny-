# -*- coding: utf-8 -*-
"""estop.py 的测试：连按判定（纯逻辑）与钩子线程（假钩子原语，不依赖真实 Win32 钩子）。"""
import ctypes
import os
import sys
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
import winapi  # noqa: E402

VK_ESCAPE = estop.VK_ESCAPE
VK_KEY_A = 0x41


class TestDoublePressJudge(unittest.TestCase):
    def test_two_presses_within_window_trigger(self):
        judge = estop.DoublePressJudge(2000)
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.0))
        self.assertFalse(judge.feed(VK_ESCAPE, False, False, 10.1))
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 11.0))

    def test_window_boundary_is_inclusive(self):
        judge = estop.DoublePressJudge(2000)
        judge.feed(VK_ESCAPE, True, False, 10.0)
        judge.feed(VK_ESCAPE, False, False, 10.5)
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 12.0))

    def test_presses_outside_window_restart_counting(self):
        judge = estop.DoublePressJudge(2000)
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.0))
        self.assertFalse(judge.feed(VK_ESCAPE, False, False, 10.1))
        # 距上次按下 2.5 秒已超出窗口：重新计数
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 12.5))
        self.assertFalse(judge.feed(VK_ESCAPE, False, False, 12.6))
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 13.0))

    def test_injected_keys_are_ignored(self):
        judge = estop.DoublePressJudge(2000)
        self.assertFalse(judge.feed(VK_ESCAPE, True, True, 10.0))
        self.assertFalse(judge.feed(VK_ESCAPE, False, True, 10.1))
        self.assertFalse(judge.feed(VK_ESCAPE, True, True, 10.2))
        # 注入按键不改变任何状态：随后一次真实按下只算第一次
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.3))
        self.assertFalse(judge.feed(VK_ESCAPE, False, False, 10.4))
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 10.5))

    def test_long_press_repeat_is_not_counted(self):
        judge = estop.DoublePressJudge(2000)
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.0))
        # 长按自动重复
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.1))
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.2))
        # 抬起后再按才算第二次
        self.assertFalse(judge.feed(VK_ESCAPE, False, False, 10.3))
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 10.4))

    def test_other_keys_are_ignored(self):
        judge = estop.DoublePressJudge(2000)
        self.assertFalse(judge.feed(VK_KEY_A, True, False, 10.0))
        self.assertFalse(judge.feed(VK_KEY_A, False, False, 10.1))
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.2))
        self.assertFalse(judge.feed(VK_ESCAPE, False, False, 10.3))
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 10.4))

    def test_trigger_requires_two_new_presses(self):
        judge = estop.DoublePressJudge(2000)
        judge.feed(VK_ESCAPE, True, False, 10.0)
        judge.feed(VK_ESCAPE, False, False, 10.1)
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 10.2))
        judge.feed(VK_ESCAPE, False, False, 10.3)
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.4))
        judge.feed(VK_ESCAPE, False, False, 10.5)
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 10.6))

    def test_reset_clears_state(self):
        judge = estop.DoublePressJudge(2000)
        judge.feed(VK_ESCAPE, True, False, 10.0)
        judge.reset()
        judge.feed(VK_ESCAPE, False, False, 10.1)
        self.assertFalse(judge.feed(VK_ESCAPE, True, False, 10.2))
        judge.feed(VK_ESCAPE, False, False, 10.3)
        self.assertTrue(judge.feed(VK_ESCAPE, True, False, 10.4))


class FakeMessage(object):
    def __init__(self, message):
        self.message = message


class TestEscStopWatcher(unittest.TestCase):
    HOOK_HANDLE = 4321
    THREAD_ID = 777

    def setUp(self):
        self.calls = {
            "next_hook": [],
            "unhook": [],
            "quit": [],
            "dispatch": 0,
            "hook_id": None,
        }
        self.stop_calls = []
        self.hook_result = self.HOOK_HANDLE
        self.peek_results = []

        def fake_set_hook(hook_id, callback):
            self.calls["hook_id"] = hook_id
            self.calls["callback"] = callback
            return self.hook_result

        def fake_call_next(hook, code, wparam, lparam):
            self.calls["next_hook"].append((hook, code, wparam, lparam))
            return 0

        def fake_peek(remove=True):
            if self.peek_results:
                return self.peek_results.pop(0)
            return None

        def fake_dispatch(message):
            self.calls["dispatch"] += 1

        def fake_unhook(hook):
            self.calls["unhook"].append(hook)

        def fake_quit(thread_id):
            self.calls["quit"].append(thread_id)
            return True

        patches = [
            mock.patch.object(estop.winapi, "create_thread_message_queue", lambda: None),
            mock.patch.object(estop.winapi, "set_windows_hook", fake_set_hook),
            mock.patch.object(estop.winapi, "unhook_windows_hook", fake_unhook),
            mock.patch.object(estop.winapi, "call_next_hook", fake_call_next),
            mock.patch.object(estop.winapi, "peek_message", fake_peek),
            mock.patch.object(estop.winapi, "translate_dispatch", fake_dispatch),
            mock.patch.object(
                estop.winapi, "get_current_thread_id", lambda: self.THREAD_ID
            ),
            mock.patch.object(estop.winapi, "post_quit_message", fake_quit),
        ]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_watcher(self, window_ms=2000):
        watcher = estop.EscStopWatcher(
            lambda: self.stop_calls.append(time.monotonic()), window_ms
        )
        self.addCleanup(watcher.stop)
        return watcher

    @staticmethod
    def keyboard_info(vk=VK_ESCAPE, flags=0):
        info = winapi.KBDLLHOOKSTRUCT()
        info.vkCode = vk
        info.flags = flags
        return ctypes.pointer(info)

    def test_start_installs_keyboard_hook_and_stop_unhooks(self):
        watcher = self.make_watcher()
        self.assertFalse(watcher.running)
        watcher.start()
        self.assertTrue(watcher.running)
        self.assertEqual(self.calls["hook_id"], winapi.WH_KEYBOARD_LL)
        watcher.stop()
        self.assertFalse(watcher.running)
        self.assertEqual(self.calls["unhook"], [self.HOOK_HANDLE])
        self.assertEqual(self.calls["quit"], [self.THREAD_ID])

    def test_start_failure_raises_esc_stop_error(self):
        self.hook_result = 0
        watcher = self.make_watcher()
        with self.assertRaises(estop.EscStopError) as ctx:
            watcher.start()
        self.assertIn("安装键盘钩子失败", str(ctx.exception))
        self.assertFalse(watcher.running)
        self.assertEqual(self.calls["unhook"], [])

    def test_stop_is_idempotent(self):
        watcher = self.make_watcher()
        watcher.start()
        watcher.stop()
        watcher.stop()
        self.assertEqual(self.calls["unhook"], [self.HOOK_HANDLE])

    def test_wm_quit_ends_thread(self):
        self.peek_results = [FakeMessage(winapi.WM_QUIT)]
        watcher = self.make_watcher()
        watcher.start()
        deadline = time.time() + 2.0
        while watcher.running and time.time() < deadline:
            time.sleep(0.01)
        self.assertFalse(watcher.running)
        self.assertEqual(self.calls["unhook"], [self.HOOK_HANDLE])

    def test_hook_callback_always_calls_next_hook(self):
        watcher = self.make_watcher()
        watcher.start()
        lparam = self.keyboard_info()
        result = watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, lparam)
        self.assertEqual(result, 0)
        self.assertEqual(len(self.calls["next_hook"]), 1)
        hook, code, wparam, forwarded = self.calls["next_hook"][0]
        self.assertEqual(hook, self.HOOK_HANDLE)
        self.assertEqual(code, winapi.HC_ACTION)
        self.assertEqual(wparam, winapi.WM_KEYDOWN)
        self.assertIs(forwarded, lparam)

        # 非 HC_ACTION 也必须放行
        watcher._on_hook(1, winapi.WM_KEYDOWN, lparam)
        self.assertEqual(len(self.calls["next_hook"]), 2)
        # 未知消息同样放行
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_CHAR, lparam)
        self.assertEqual(len(self.calls["next_hook"]), 3)
        self.assertEqual(self.stop_calls, [])

    def test_double_esc_triggers_on_stop_once(self):
        watcher = self.make_watcher(window_ms=60000)
        watcher.start()
        down = self.keyboard_info()
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, down)
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYUP, down)
        self.assertEqual(self.stop_calls, [])
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_SYSKEYDOWN, down)
        self.assertEqual(len(self.stop_calls), 1)
        # 触发后继续连按也不再触发
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYUP, down)
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, down)
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYUP, down)
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, down)
        self.assertEqual(len(self.stop_calls), 1)

    def test_injected_esc_does_not_trigger(self):
        watcher = self.make_watcher(window_ms=60000)
        watcher.start()
        injected = self.keyboard_info(flags=winapi.LLKHF_INJECTED)
        for _ in range(4):
            watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, injected)
            watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYUP, injected)
        self.assertEqual(self.stop_calls, [])
        self.assertEqual(len(self.calls["next_hook"]), 8)

    def test_on_stop_exception_is_swallowed(self):
        def broken_on_stop():
            raise RuntimeError("on_stop boom")

        watcher = estop.EscStopWatcher(broken_on_stop)
        self.addCleanup(watcher.stop)
        watcher.start()
        down = self.keyboard_info()
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, down)
        watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYUP, down)
        result = watcher._on_hook(winapi.HC_ACTION, winapi.WM_KEYDOWN, down)
        self.assertEqual(result, 0)
        self.assertEqual(len(self.calls["next_hook"]), 3)


if __name__ == "__main__":
    unittest.main()
