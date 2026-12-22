# -*- coding: utf-8 -*-
"""winapi.py 的单元测试（需要真实 GUI 环境：Wine + Xvfb）。"""
import ctypes
import os
import queue
import sys
import threading
import time
import unittest

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

SRC_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

import winapi  # noqa: E402


def pump(root, seconds):
    deadline = time.time() + seconds
    while time.time() < deadline:
        root.update()
        time.sleep(0.01)


def make_tk_root():
    import tkinter as tk

    root = tk.Tk()
    root.attributes("-topmost", True)
    return root


class TestConstantsAndStructs(unittest.TestCase):
    def test_required_exports(self):
        required_names = [
            "INPUT_MOUSE", "INPUT_KEYBOARD",
            "KEYEVENTF_EXTENDEDKEY", "KEYEVENTF_KEYUP", "KEYEVENTF_UNICODE",
            "MOUSEEVENTF_MOVE", "MOUSEEVENTF_LEFTDOWN", "MOUSEEVENTF_LEFTUP",
            "MOUSEEVENTF_RIGHTDOWN", "MOUSEEVENTF_RIGHTUP",
            "MOUSEEVENTF_MIDDLEDOWN", "MOUSEEVENTF_MIDDLEUP",
            "MOUSEEVENTF_WHEEL", "MOUSEEVENTF_ABSOLUTE",
            "MOD_ALT", "MOD_CONTROL", "MOD_SHIFT", "MOD_WIN",
            "WH_KEYBOARD_LL", "WH_MOUSE_LL",
            "LLKHF_INJECTED", "LLMHF_INJECTED", "LLKHF_EXTENDED",
            "WM_HOTKEY", "WM_QUIT",
            "WM_KEYDOWN", "WM_KEYUP", "WM_SYSKEYDOWN", "WM_SYSKEYUP",
            "WM_MOUSEMOVE", "WM_LBUTTONDOWN", "WM_LBUTTONUP",
            "WM_RBUTTONDOWN", "WM_RBUTTONUP", "WM_MBUTTONDOWN", "WM_MBUTTONUP",
            "WM_MOUSEWHEEL",
            "VK_SHIFT", "VK_CONTROL", "VK_MENU", "VK_ESCAPE", "VK_LWIN", "VK_RWIN",
            "POINT", "MSG", "INPUT", "KEYBDINPUT", "MOUSEINPUT", "HARDWAREINPUT",
            "KBDLLHOOKSTRUCT", "MSLLHOOKSTRUCT", "HOOKPROC",
            "ULONG_PTR", "LONG_PTR", "LRESULT", "WPARAM", "LPARAM",
            "KEY_NAME_TO_VK", "VK_TO_KEY_NAME", "MODIFIER_FAMILY", "EXTENDED_VKS",
            "set_dpi_aware", "get_screen_size", "get_cursor_pos", "get_pixels",
            "send_inputs", "key_input", "mouse_abs_input", "mouse_wheel_input",
            "parse_key_combo", "format_key_combo", "parse_modifiers", "format_modifiers",
            "send_combo", "send_key_combo",
            "send_text", "parse_hotkey", "get_double_click_time", "HotkeyManager",
            "create_thread_message_queue", "set_windows_hook", "unhook_windows_hook",
            "call_next_hook", "peek_message", "translate_dispatch",
            "get_current_thread_id", "post_quit_message",
        ]
        for name in required_names:
            self.assertTrue(hasattr(winapi, name), "缺少导出名: %s" % name)

    def test_constant_values(self):
        self.assertEqual(winapi.INPUT_MOUSE, 0)
        self.assertEqual(winapi.INPUT_KEYBOARD, 1)
        self.assertEqual(winapi.KEYEVENTF_EXTENDEDKEY, 0x0001)
        self.assertEqual(winapi.KEYEVENTF_KEYUP, 0x0002)
        self.assertEqual(winapi.KEYEVENTF_UNICODE, 0x0004)
        self.assertEqual(winapi.MOUSEEVENTF_MOVE, 0x0001)
        self.assertEqual(winapi.MOUSEEVENTF_LEFTDOWN, 0x0002)
        self.assertEqual(winapi.MOUSEEVENTF_LEFTUP, 0x0004)
        self.assertEqual(winapi.MOUSEEVENTF_RIGHTDOWN, 0x0008)
        self.assertEqual(winapi.MOUSEEVENTF_RIGHTUP, 0x0010)
        self.assertEqual(winapi.MOUSEEVENTF_MIDDLEDOWN, 0x0020)
        self.assertEqual(winapi.MOUSEEVENTF_MIDDLEUP, 0x0040)
        self.assertEqual(winapi.MOUSEEVENTF_WHEEL, 0x0800)
        self.assertEqual(winapi.MOUSEEVENTF_ABSOLUTE, 0x8000)
        self.assertEqual(winapi.MOD_ALT, 0x0001)
        self.assertEqual(winapi.MOD_CONTROL, 0x0002)
        self.assertEqual(winapi.MOD_SHIFT, 0x0004)
        self.assertEqual(winapi.MOD_WIN, 0x0008)
        self.assertEqual(winapi.WH_KEYBOARD_LL, 13)
        self.assertEqual(winapi.WH_MOUSE_LL, 14)
        self.assertEqual(winapi.LLKHF_INJECTED, 0x00000010)
        self.assertEqual(winapi.LLMHF_INJECTED, 0x00000001)
        self.assertEqual(winapi.LLKHF_EXTENDED, 0x00000001)
        self.assertEqual(winapi.WM_HOTKEY, 0x0312)
        self.assertEqual(winapi.WM_QUIT, 0x0012)
        self.assertEqual(winapi.VK_SHIFT, 0x10)
        self.assertEqual(winapi.VK_CONTROL, 0x11)
        self.assertEqual(winapi.VK_MENU, 0x12)
        self.assertEqual(winapi.VK_ESCAPE, 0x1B)
        self.assertEqual(winapi.VK_LWIN, 0x5B)
        self.assertEqual(winapi.VK_RWIN, 0x5C)
        self.assertEqual(winapi.WM_MOUSEWHEEL, 0x020A)

    def test_struct_sizes(self):
        self.assertEqual(ctypes.sizeof(winapi.INPUT), 40)
        self.assertEqual(ctypes.sizeof(winapi.POINT), 8)
        self.assertEqual(ctypes.sizeof(winapi.KEYBDINPUT), 24)
        self.assertEqual(ctypes.sizeof(winapi.MOUSEINPUT), 32)
        self.assertEqual(ctypes.sizeof(winapi.KBDLLHOOKSTRUCT), 24)
        self.assertEqual(ctypes.sizeof(winapi.MSLLHOOKSTRUCT), 32)

    def test_screen_and_cursor(self):
        winapi.set_dpi_aware()
        self.assertEqual(winapi.get_screen_size(), (1920, 1080))
        position = winapi.get_cursor_pos()
        self.assertEqual(len(position), 2)
        self.assertIsInstance(position[0], int)
        self.assertIsInstance(position[1], int)
        self.assertGreaterEqual(winapi.get_double_click_time(), 0)


class TestKeyboardTables(unittest.TestCase):
    def test_key_name_table(self):
        table = winapi.KEY_NAME_TO_VK
        for name in table:
            self.assertEqual(name, name.lower())
        self.assertEqual(table["a"], 0x41)
        self.assertEqual(table["z"], 0x5A)
        self.assertEqual(table["0"], 0x30)
        self.assertEqual(table["9"], 0x39)
        self.assertEqual(table["f1"], 0x70)
        self.assertEqual(table["f24"], 0x87)
        self.assertEqual(table["enter"], 0x0D)
        self.assertEqual(table["tab"], 0x09)
        self.assertEqual(table["esc"], 0x1B)
        self.assertEqual(table["space"], 0x20)
        self.assertEqual(table["backspace"], 0x08)
        self.assertEqual(table["delete"], 0x2E)
        self.assertEqual(table["insert"], 0x2D)
        self.assertEqual(table["home"], 0x24)
        self.assertEqual(table["end"], 0x23)
        self.assertEqual(table["pageup"], 0x21)
        self.assertEqual(table["pagedown"], 0x22)
        self.assertEqual(table["up"], 0x26)
        self.assertEqual(table["down"], 0x28)
        self.assertEqual(table["left"], 0x25)
        self.assertEqual(table["right"], 0x27)
        self.assertEqual(table["-"], 0xBD)
        self.assertEqual(table["="], 0xBB)
        self.assertEqual(table[","], 0xBC)
        self.assertEqual(table["."], 0xBE)
        self.assertEqual(table["/"], 0xBF)
        self.assertEqual(table[";"], 0xBA)
        self.assertEqual(table["'"], 0xDE)
        self.assertEqual(table["["], 0xDB)
        self.assertEqual(table["]"], 0xDD)
        self.assertEqual(table["\\"], 0xDC)
        self.assertEqual(table["`"], 0xC0)
        self.assertEqual(table["return"], 0x0D)
        self.assertEqual(table["escape"], 0x1B)
        self.assertEqual(table["del"], 0x2E)
        self.assertEqual(table["ins"], 0x2D)
        self.assertEqual(table["pgup"], 0x21)
        self.assertEqual(table["pgdn"], 0x22)

    def test_reverse_table_and_modifier_family(self):
        reverse = winapi.VK_TO_KEY_NAME
        self.assertEqual(reverse[0x43], "c")
        self.assertEqual(reverse[0x26], "up")
        self.assertEqual(reverse[0x28], "down")
        self.assertEqual(reverse[0x0D], "enter")
        self.assertEqual(reverse[0x25], "left")
        self.assertEqual(reverse[0x27], "right")
        for modifier_vk in (winapi.VK_SHIFT, winapi.VK_CONTROL, winapi.VK_MENU, winapi.VK_LWIN, winapi.VK_RWIN):
            self.assertNotIn(modifier_vk, reverse)

        family = winapi.MODIFIER_FAMILY
        self.assertEqual(family[winapi.VK_SHIFT], "shift")
        self.assertEqual(family[0xA0], "shift")
        self.assertEqual(family[0xA1], "shift")
        self.assertEqual(family[winapi.VK_CONTROL], "ctrl")
        self.assertEqual(family[0xA2], "ctrl")
        self.assertEqual(family[0xA3], "ctrl")
        self.assertEqual(family[winapi.VK_MENU], "alt")
        self.assertEqual(family[0xA4], "alt")
        self.assertEqual(family[0xA5], "alt")
        self.assertEqual(family[winapi.VK_LWIN], "win")
        self.assertEqual(family[winapi.VK_RWIN], "win")

    def test_extended_vks(self):
        expected = {
            0x21, 0x22, 0x23, 0x24,
            0x25, 0x26, 0x27, 0x28,
            0x2D, 0x2E, 0x90, 0xA3, 0xA5, 0x5B, 0x5C,
        }
        self.assertEqual(set(winapi.EXTENDED_VKS), expected)

    def test_parse_key_combo(self):
        modifiers, vk = winapi.parse_key_combo("shift+ctrl+alt+c")
        self.assertEqual(vk, 0x43)
        self.assertEqual(set(modifiers), {winapi.VK_SHIFT, winapi.VK_CONTROL, winapi.VK_MENU})

        modifiers, vk = winapi.parse_key_combo("ctrl+shift+esc")
        self.assertEqual(vk, 0x1B)
        self.assertEqual(set(modifiers), {winapi.VK_CONTROL, winapi.VK_SHIFT})

        modifiers, vk = winapi.parse_key_combo("alt+tab")
        self.assertEqual(modifiers, [winapi.VK_MENU])
        self.assertEqual(vk, 0x09)

        self.assertEqual(winapi.parse_key_combo("down"), ([], 0x28))
        self.assertEqual(winapi.parse_key_combo("-"), ([], 0xBD))
        self.assertEqual(winapi.parse_key_combo("CTRL+C"), ([winapi.VK_CONTROL], 0x43))
        self.assertEqual(winapi.parse_key_combo("return"), ([], 0x0D))
        self.assertEqual(winapi.parse_key_combo("win+space"), ([winapi.VK_LWIN], 0x20))

        for bad in ("", "   ", "ctrl+", "+", "+a", "ctrl+a+b", "a+ctrl", "unknownkey", "ctrl+unknown"):
            with self.assertRaises(ValueError) as ctx:
                winapi.parse_key_combo(bad)
            self.assertIn("无法识别的按键组合", str(ctx.exception))

    def test_format_key_combo(self):
        self.assertEqual(
            winapi.format_key_combo([winapi.VK_SHIFT, winapi.VK_CONTROL, winapi.VK_MENU], 0x43),
            "ctrl+alt+shift+c",
        )
        self.assertEqual(winapi.format_key_combo([], 0x26), "up")
        self.assertEqual(winapi.format_key_combo([], 0x28), "down")
        self.assertEqual(winapi.format_key_combo([], 0x0D), "enter")
        self.assertEqual(
            winapi.format_key_combo([winapi.VK_CONTROL, winapi.VK_RWIN, winapi.VK_SHIFT, winapi.VK_CONTROL], 0x41),
            "ctrl+shift+win+a",
        )
        self.assertEqual(winapi.format_key_combo([0xA3], 0x45), "ctrl+e")
        self.assertIsNone(winapi.format_key_combo([], 0xFF))
        self.assertIsNone(winapi.format_key_combo([winapi.VK_CONTROL], 0xFF))

    def test_parse_modifiers(self):
        self.assertEqual(winapi.parse_modifiers(""), [])
        self.assertEqual(winapi.parse_modifiers("   "), [])
        self.assertEqual(winapi.parse_modifiers(None), [])
        self.assertEqual(
            winapi.parse_modifiers("shift+ctrl+alt+win"),
            [winapi.VK_CONTROL, winapi.VK_MENU, winapi.VK_SHIFT, winapi.VK_LWIN],
        )
        self.assertEqual(
            winapi.parse_modifiers("CTRL+Control+shift+SHIFT"),
            [winapi.VK_CONTROL, winapi.VK_SHIFT],
        )
        self.assertEqual(winapi.parse_modifiers("windows"), [winapi.VK_LWIN])
        for bad in ("ctrl+", "+", "+ctrl", "ctrl++shift", "c", "ctrl+c", "unknown", 123):
            with self.assertRaises(ValueError) as ctx:
                winapi.parse_modifiers(bad)
            self.assertIn("无法识别的修饰键", str(ctx.exception))

    def test_format_modifiers(self):
        self.assertEqual(winapi.format_modifiers([]), "")
        self.assertEqual(
            winapi.format_modifiers([winapi.VK_LWIN, winapi.VK_SHIFT, winapi.VK_MENU, winapi.VK_CONTROL]),
            "ctrl+alt+shift+win",
        )
        self.assertEqual(winapi.format_modifiers([0xA3, winapi.VK_RMENU]), "ctrl+alt")
        self.assertEqual(
            winapi.format_modifiers([winapi.VK_CONTROL, winapi.VK_LCONTROL, winapi.VK_CONTROL]),
            "ctrl",
        )
        for bad in ([0xFF], [winapi.VK_CONTROL, 0x43], ["x"]):
            with self.assertRaises(ValueError) as ctx:
                winapi.format_modifiers(bad)
            self.assertIn("无法识别的修饰键", str(ctx.exception))

    def test_parse_hotkey(self):
        self.assertEqual(
            winapi.parse_hotkey("Ctrl+Alt+F9"),
            (winapi.MOD_CONTROL | winapi.MOD_ALT, 0x78),
        )
        self.assertEqual(
            winapi.parse_hotkey("shift+ctrl+alt+c"),
            (winapi.MOD_SHIFT | winapi.MOD_CONTROL | winapi.MOD_ALT, 0x43),
        )
        self.assertEqual(
            winapi.parse_hotkey("win+a"),
            (winapi.MOD_WIN, 0x41),
        )
        for bad in ("ctrl+alt", "bogus", "a+b"):
            with self.assertRaises(ValueError) as ctx:
                winapi.parse_hotkey(bad)
            self.assertIn("无法识别的热键", str(ctx.exception))

    def test_input_constructors(self):
        item = winapi.key_input(0x26)
        self.assertEqual(item.type, winapi.INPUT_KEYBOARD)
        self.assertEqual(item.ki.wVk, 0x26)
        self.assertTrue(item.ki.dwFlags & winapi.KEYEVENTF_EXTENDEDKEY)
        self.assertFalse(item.ki.dwFlags & winapi.KEYEVENTF_KEYUP)

        plain = winapi.key_input(0x41)
        self.assertIsInstance(plain.ki.wScan, int)
        self.assertNotEqual(plain.ki.wScan, 0)
        self.assertFalse(plain.ki.dwFlags & winapi.KEYEVENTF_EXTENDEDKEY)

        released = winapi.key_input(0x41, up=True)
        self.assertTrue(released.ki.dwFlags & winapi.KEYEVENTF_KEYUP)

        forced = winapi.key_input(0x41, extended=True)
        self.assertTrue(forced.ki.dwFlags & winapi.KEYEVENTF_EXTENDEDKEY)

        screen = (1920, 1080)
        mouse = winapi.mouse_abs_input(100, 50, winapi.MOUSEEVENTF_MOVE, screen)
        self.assertEqual(mouse.type, winapi.INPUT_MOUSE)
        self.assertEqual(mouse.mi.dx, int(round(100 * 65535.0 / 1919)))
        self.assertEqual(mouse.mi.dy, int(round(50 * 65535.0 / 1079)))
        self.assertEqual(mouse.mi.dwFlags, winapi.MOUSEEVENTF_MOVE | winapi.MOUSEEVENTF_ABSOLUTE)

        wheel_up = winapi.mouse_wheel_input(120)
        self.assertEqual(wheel_up.type, winapi.INPUT_MOUSE)
        self.assertEqual(wheel_up.mi.dwFlags, winapi.MOUSEEVENTF_WHEEL)
        self.assertEqual(wheel_up.mi.mouseData, 120)
        wheel_down = winapi.mouse_wheel_input(-120)
        self.assertEqual(wheel_down.mi.mouseData, 0xFFFFFF88)

        winapi.send_inputs([])  # 空列表直接返回


class TestKeyboardInput(unittest.TestCase):
    def test_send_key_combo_and_text(self):
        root = make_tk_root()
        try:
            import tkinter as tk

            root.title("winapi_keyboard_test")
            root.geometry("360x160+260+200")
            entry1 = tk.Entry(root, font=("Tahoma", 12))
            entry2 = tk.Entry(root, font=("Tahoma", 12))
            entry1.pack(fill="x", padx=10, pady=10)
            entry2.pack(fill="x", padx=10, pady=10)
            entry1.insert(0, "hello")
            seen_keys = []
            root.bind_all("<Key>", lambda event: seen_keys.append(event.keysym))
            root.update()
            entry1.focus_force()
            root.update()
            time.sleep(0.4)
            root.update()
            size = winapi.get_screen_size()
            cx = entry1.winfo_rootx() + entry1.winfo_width() // 2
            cy = entry1.winfo_rooty() + entry1.winfo_height() // 2
            done = threading.Event()

            def worker():
                try:
                    time.sleep(0.4)
                    winapi.send_inputs([winapi.mouse_abs_input(cx, cy, winapi.MOUSEEVENTF_MOVE, size)])
                    time.sleep(0.08)
                    winapi.send_inputs([winapi.mouse_abs_input(cx, cy, winapi.MOUSEEVENTF_LEFTDOWN, size)])
                    time.sleep(0.04)
                    winapi.send_inputs([winapi.mouse_abs_input(cx, cy, winapi.MOUSEEVENTF_LEFTUP, size)])
                    time.sleep(0.25)
                    winapi.send_key_combo("ctrl+a")
                    time.sleep(0.15)
                    winapi.send_key_combo("ctrl+c")
                    time.sleep(0.30)
                    winapi.send_key_combo("tab")
                    time.sleep(0.25)
                    winapi.send_key_combo("ctrl+v")
                    time.sleep(0.30)
                    winapi.send_text("中文AB")
                    time.sleep(0.30)
                    winapi.send_key_combo("down")
                    time.sleep(0.12)
                    winapi.send_key_combo("up")
                finally:
                    time.sleep(0.35)
                    done.set()

            thread = threading.Thread(target=worker)
            thread.daemon = True
            thread.start()
            deadline = time.time() + 10.0
            while not done.is_set() and time.time() < deadline:
                root.update()
                time.sleep(0.01)
            pump(root, 0.3)
            thread.join(1.0)
            self.assertEqual(entry2.get(), "hello中文AB")
            self.assertIn("Down", seen_keys)
            self.assertIn("Up", seen_keys)
        finally:
            root.destroy()

    def test_send_key_combo_down_up_and_invalid_action(self):
        with self.assertRaises(ValueError):
            winapi.send_key_combo("ctrl+a", action="bogus")
        # down / up 成对发送，确保不遗留按下的键
        winapi.send_key_combo("ctrl+a", action="down", gap=0.01)
        time.sleep(0.05)
        winapi.send_key_combo("ctrl+a", action="up", gap=0.01)
        time.sleep(0.05)


class TestMouseAndPixels(unittest.TestCase):
    def test_mouse_move_and_click(self):
        root = make_tk_root()
        try:
            import tkinter as tk

            root.title("winapi_mouse_test")
            root.geometry("320x220+420+320")
            canvas = tk.Canvas(root, bg="#FFFFFF", highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            events = []
            canvas.bind("<Button-1>", lambda e: events.append((e.x_root, e.y_root)))
            root.update()
            time.sleep(0.4)
            root.update()
            cx = root.winfo_rootx() + root.winfo_width() // 2
            cy = root.winfo_rooty() + root.winfo_height() // 2
            size = winapi.get_screen_size()
            positions = []
            done = threading.Event()

            def worker():
                try:
                    time.sleep(0.4)
                    winapi.send_inputs([winapi.mouse_abs_input(cx, cy, winapi.MOUSEEVENTF_MOVE, size)])
                    time.sleep(0.12)
                    positions.append(winapi.get_cursor_pos())
                    winapi.send_inputs([winapi.mouse_abs_input(cx, cy, winapi.MOUSEEVENTF_LEFTDOWN, size)])
                    time.sleep(0.05)
                    winapi.send_inputs([winapi.mouse_abs_input(cx, cy, winapi.MOUSEEVENTF_LEFTUP, size)])
                finally:
                    time.sleep(0.25)
                    done.set()

            thread = threading.Thread(target=worker)
            thread.daemon = True
            thread.start()
            deadline = time.time() + 8.0
            while not done.is_set() and time.time() < deadline:
                root.update()
                time.sleep(0.01)
            pump(root, 0.25)
            thread.join(1.0)

            self.assertTrue(positions, "未读取到光标位置")
            self.assertLessEqual(abs(positions[0][0] - cx), 2)
            self.assertLessEqual(abs(positions[0][1] - cy), 2)
            self.assertTrue(events, "未收到鼠标点击事件")
            self.assertLessEqual(abs(events[0][0] - cx), 2)
            self.assertLessEqual(abs(events[0][1] - cy), 2)
        finally:
            root.destroy()

    def test_get_pixels(self):
        root = make_tk_root()
        try:
            root.title("winapi_pixel_test")
            root.geometry("240x140+120+120")
            root.configure(bg="#2F6FEB")
            root.update()
            time.sleep(0.4)
            root.update()
            cx = root.winfo_rootx() + root.winfo_width() // 2
            cy = root.winfo_rooty() + root.winfo_height() // 2
            points = [
                (cx - 20 + col * 10, cy - 20 + row * 10)
                for row in range(5)
                for col in range(5)
            ]
            pixels = winapi.get_pixels(points)
            self.assertEqual(len(pixels), 25)
            for pixel in pixels:
                self.assertEqual(pixel, 0x00EB6F2F)
            self.assertEqual(winapi.get_pixels([(5000, 5000)]), [0xFFFFFFFF])
            self.assertEqual(winapi.get_pixels([]), [])
        finally:
            root.destroy()


class TestHotkeyManager(unittest.TestCase):
    def test_register_trigger_conflict_and_stop(self):
        received = queue.Queue()
        manager = winapi.HotkeyManager(
            lambda hotkey_id: received.put(hotkey_id),
            {1: "Ctrl+Alt+F9", 2: "Ctrl+Alt+F10"},
        )
        second = None
        third = None
        try:
            manager.start()
            self.assertEqual(manager.failed, [])
            time.sleep(0.1)
            winapi.send_inputs([winapi.key_input(winapi.VK_CONTROL), winapi.key_input(winapi.VK_MENU)])
            time.sleep(0.05)
            winapi.send_inputs([winapi.key_input(0x78), winapi.key_input(0x78, up=True)])
            time.sleep(0.05)
            winapi.send_inputs([winapi.key_input(winapi.VK_MENU, up=True), winapi.key_input(winapi.VK_CONTROL, up=True)])
            hotkey_id = received.get(timeout=1.5)
            self.assertEqual(hotkey_id, 1)

            second = winapi.HotkeyManager(lambda hid: None, {1: "Ctrl+Alt+F9"})
            second.start()
            self.assertEqual(len(second.failed), 1)
            self.assertEqual(second.failed[0][0], 1)
            self.assertEqual(second.failed[0][1], "Ctrl+Alt+F9")
            self.assertTrue(second.failed[0][2])
            second.stop()
            self.assertFalse(second._thread.is_alive())
            second.stop()  # 重复 stop 安全

            manager.stop()
            self.assertFalse(manager._thread.is_alive())

            third = winapi.HotkeyManager(lambda hid: None, {1: "Ctrl+Alt+F9"})
            third.start()
            self.assertEqual(third.failed, [])
            third.stop()
            self.assertFalse(third._thread.is_alive())
        finally:
            for instance in (second, third, manager):
                if instance is not None:
                    instance.stop()

    def test_invalid_combo_goes_to_failed(self):
        manager = winapi.HotkeyManager(lambda hid: None, {7: "ctrl+alt", 8: "Ctrl+Alt+F12"})
        try:
            manager.start()
            failed_ids = [item[0] for item in manager.failed]
            self.assertIn(7, failed_ids)
            self.assertNotIn(8, failed_ids)
            for hotkey_id, combo, reason in manager.failed:
                self.assertEqual(hotkey_id, 7)
                self.assertEqual(combo, "ctrl+alt")
                self.assertTrue(reason)
            manager.stop()
            self.assertFalse(manager._thread.is_alive())
        finally:
            manager.stop()

    def test_stop_without_start(self):
        manager = winapi.HotkeyManager(lambda hid: None, {})
        manager.stop()
        manager.stop()


class TestHookPrimitives(unittest.TestCase):
    def test_keyboard_hook_receives_injected_key_and_exits(self):
        class HookThread(threading.Thread):
            def __init__(self):
                threading.Thread.__init__(self)
                self.daemon = True
                self.ready = threading.Event()
                self.stop_event = threading.Event()
                self.done = threading.Event()
                self.events = []
                self.hook = 0
                self.error = None
                self.proc = winapi.HOOKPROC(self._callback)

            def _callback(self, code, wparam, lparam):
                try:
                    if code == 0:  # HC_ACTION
                        info = ctypes.cast(lparam, ctypes.POINTER(winapi.KBDLLHOOKSTRUCT)).contents
                        self.events.append({
                            "vk": int(info.vkCode),
                            "flags": int(info.flags),
                            "message": int(wparam),
                        })
                except Exception:
                    pass
                return winapi.call_next_hook(self.hook, code, wparam, lparam)

            def run(self):
                try:
                    winapi.create_thread_message_queue()
                    self.hook = winapi.set_windows_hook(winapi.WH_KEYBOARD_LL, self.proc)
                    if not self.hook:
                        self.error = "set_windows_hook 失败"
                finally:
                    self.ready.set()
                try:
                    while not self.stop_event.is_set() and not self.error:
                        message = winapi.peek_message(True)
                        if message is not None:
                            winapi.translate_dispatch(message)
                        else:
                            time.sleep(0.002)
                finally:
                    winapi.unhook_windows_hook(self.hook)
                    self.hook = 0
                    self.done.set()

        hook_thread = HookThread()
        hook_thread.start()
        try:
            self.assertTrue(hook_thread.ready.wait(5.0), "钩子线程未就绪")
            self.assertIsNone(hook_thread.error)
            time.sleep(0.2)
            winapi.send_inputs([winapi.key_input(0x41), winapi.key_input(0x41, up=True)])
            deadline = time.time() + 2.0
            while time.time() < deadline:
                if any(e["vk"] == 0x41 for e in hook_thread.events):
                    break
                time.sleep(0.05)
            key_events = [e for e in hook_thread.events if e["vk"] == 0x41]
            self.assertTrue(key_events, "钩子未收到注入的按键事件")
            self.assertTrue(all(e["flags"] & winapi.LLKHF_INJECTED for e in key_events))
        finally:
            hook_thread.stop_event.set()
            hook_thread.join(2.0)
        self.assertFalse(hook_thread.is_alive())
        self.assertTrue(hook_thread.done.is_set())

    def test_message_primitives(self):
        self.assertIsInstance(winapi.get_current_thread_id(), int)
        self.assertGreater(winapi.get_current_thread_id(), 0)
        ready = threading.Event()
        state = {"thread_id": 0, "got_quit": False}

        def worker():
            winapi.create_thread_message_queue()
            state["thread_id"] = winapi.get_current_thread_id()
            ready.set()
            deadline = time.time() + 2.0
            while time.time() < deadline:
                message = winapi.peek_message(True)
                if message is not None and message.message == winapi.WM_QUIT:
                    state["got_quit"] = True
                    break
                time.sleep(0.01)

        thread = threading.Thread(target=worker)
        thread.daemon = True
        thread.start()
        try:
            self.assertTrue(ready.wait(2.0))
            result = winapi.post_quit_message(state["thread_id"])
            self.assertIsInstance(result, bool)
            thread.join(2.0)
            self.assertTrue(state["got_quit"])
        finally:
            thread.join(1.0)


if __name__ == "__main__":
    unittest.main()
