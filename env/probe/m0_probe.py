# -*- coding: utf-8 -*-
"""M0 环境探针：在 Wine(win7) + Python 3.8.6 x64 下验证方案依赖的 Win32 能力。

运行：wine C:\\Python38\\python.exe Z:\\opt\\probe\\m0_probe.py
每项输出 [PASS]/[FAIL]，末尾输出 ===M0_JSON=== 加汇总 JSON。
"""
import ctypes
import ctypes.wintypes as wt
import json
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import traceback

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t
LRESULT = LONG_PTR
WPARAM = ULONG_PTR
LPARAM = LONG_PTR

# 消息与钩子常量
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
HC_ACTION = 0
LLKHF_INJECTED = 0x00000010
LLMHF_INJECTED = 0x00000001
PM_REMOVE = 0x0001
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_MOUSEWHEEL = 0x020A
WM_HOTKEY = 0x0312

# 输入常量
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000

# 虚拟键
VK_TAB = 0x09
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_UP = 0x26
VK_DOWN = 0x28
VK_F9 = 0x78
VK_A = 0x41
# 需要带扩展键标志的按键（方向键、编辑键区、右 Ctrl/Alt）
EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2D, 0x2E, 0x90, 0xA3, 0xA5}

# 窗口样式
WS_POPUP = 0x80000000
WS_VISIBLE = 0x10000000
WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
GWL_EXSTYLE = -20
LWA_ALPHA = 0x00000002
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class MSG(ctypes.Structure):
    _fields_ = [
        ("hwnd", ctypes.c_void_p),
        ("message", wt.UINT),
        ("wParam", WPARAM),
        ("lParam", LPARAM),
        ("time", wt.DWORD),
        ("pt", POINT),
        ("lPrivate", wt.DWORD),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wt.LONG),
        ("dy", wt.LONG),
        ("mouseData", wt.DWORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wt.WORD),
        ("wScan", wt.WORD),
        ("dwFlags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", INPUT_UNION)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, wt.UINT, WPARAM, LPARAM)


class WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", ctypes.c_void_p),
        ("hIcon", ctypes.c_void_p),
        ("hCursor", ctypes.c_void_p),
        ("hbrBackground", ctypes.c_void_p),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", ctypes.c_void_p),
    ]


# ---------- 显式声明 argtypes / restype，避免 64 位下指针被截断 ----------
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.SetProcessDPIAware.argtypes = []
user32.SetProcessDPIAware.restype = wt.BOOL

user32.GetDC.argtypes = [ctypes.c_void_p]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.ReleaseDC.restype = ctypes.c_int
gdi32.GetPixel.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.GetPixel.restype = wt.DWORD

user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wt.BOOL

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wt.BOOL

user32.PeekMessageW.argtypes = [ctypes.POINTER(MSG), ctypes.c_void_p, wt.UINT, wt.UINT, wt.UINT]
user32.PeekMessageW.restype = wt.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(MSG)]
user32.TranslateMessage.restype = wt.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(MSG)]
user32.DispatchMessageW.restype = LRESULT

user32.RegisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.UnregisterHotKey.restype = wt.BOOL

user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
user32.RegisterClassExW.restype = wt.ATOM
user32.UnregisterClassW.argtypes = [wt.LPCWSTR, ctypes.c_void_p]
user32.UnregisterClassW.restype = wt.BOOL
user32.CreateWindowExW.argtypes = [
    wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
]
user32.CreateWindowExW.restype = ctypes.c_void_p
user32.DefWindowProcW.argtypes = [ctypes.c_void_p, wt.UINT, WPARAM, LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.SetLayeredWindowAttributes.argtypes = [ctypes.c_void_p, wt.DWORD, wt.BYTE, wt.DWORD]
user32.SetLayeredWindowAttributes.restype = wt.BOOL
user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
user32.GetWindowLongW.restype = wt.LONG
user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
user32.IsWindowVisible.restype = wt.BOOL
user32.DestroyWindow.argtypes = [ctypes.c_void_p]
user32.DestroyWindow.restype = wt.BOOL

kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wt.DWORD


# ---------- 结果记录 ----------
RESULTS = []


def record(name, status, detail="", data=None):
    item = {"name": name, "status": status, "detail": detail, "data": data or {}}
    RESULTS.append(item)
    print("[%s] %s  %s" % (status, name, detail), flush=True)


def run_test(name, func):
    try:
        status, detail, data = func()
        record(name, status, detail, data)
    except Exception as exc:
        detail = "%s: %s" % (type(exc).__name__, exc)
        record(name, "FAIL", detail, {"traceback": traceback.format_exc()})


# ---------- 输入构造与发送 ----------
def key_input(vk, up=False, extended=False):
    scan = user32.MapVirtualKeyW(vk, 0)
    flags = 0
    if extended or vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    if up:
        flags |= KEYEVENTF_KEYUP
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return item


def mouse_abs_input(x, y, flags, screen_size):
    width, height = screen_size
    nx = int(round(x * 65535.0 / max(width - 1, 1)))
    ny = int(round(y * 65535.0 / max(height - 1, 1)))
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi = MOUSEINPUT(
        dx=nx, dy=ny, mouseData=0,
        dwFlags=flags | MOUSEEVENTF_ABSOLUTE, time=0, dwExtraInfo=0,
    )
    return item


def send_inputs(items):
    count = len(items)
    array = (INPUT * count)(*items)
    sent = user32.SendInput(count, array, ctypes.sizeof(INPUT))
    if sent != count:
        raise OSError("SendInput 发送 %d/%d，GetLastError=%d" % (sent, count, ctypes.get_last_error()))
    return sent


def tap_key(vk):
    extended = vk in EXTENDED_VKS
    send_inputs([key_input(vk, up=False, extended=extended), key_input(vk, up=True, extended=extended)])


def send_combo(modifiers, vk, gap=0.04):
    if modifiers:
        send_inputs([key_input(mod) for mod in modifiers])
        time.sleep(gap)
    send_inputs([key_input(vk, up=False), key_input(vk, up=True)])
    time.sleep(gap)
    if modifiers:
        send_inputs([key_input(mod, up=True) for mod in reversed(modifiers)])
        time.sleep(gap)


def screen_size():
    return user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)


# ---------- 各项测试 ----------
def test_python_env():
    ver = sys.version_info
    bits = struct.calcsize("P") * 8
    windows_version = sys.getwindowsversion()
    import tkinter
    tcl_version = tkinter.Tcl().eval("info patchlevel")
    input_size = ctypes.sizeof(INPUT)
    expected_size = 40 if bits == 64 else 28
    ok = (
        tuple(ver[:3]) == (3, 8, 6)
        and bits == 64
        and (windows_version.major, windows_version.minor) == (6, 1)
        and input_size == expected_size
    )
    detail = "Python %d.%d.%d %d位, Windows %d.%d.%d, Tk %s, sizeof(INPUT)=%d" % (
        ver.major, ver.minor, ver.micro, bits,
        windows_version.major, windows_version.minor, windows_version.build,
        tcl_version, input_size,
    )
    data = {
        "python": platform.python_version(),
        "bits": bits,
        "windows_version": [windows_version.major, windows_version.minor, windows_version.build],
        "platform": platform.platform(),
        "tk_version": tkinter.TkVersion,
        "tcl_patchlevel": tcl_version,
        "input_struct_size": input_size,
        "sendinput_struct_ok": input_size == expected_size,
    }
    return ("PASS" if ok else "FAIL"), detail, data


def test_screen():
    dpi_ok = bool(user32.SetProcessDPIAware())
    width, height = screen_size()
    status = "PASS" if width > 0 and height > 0 else "FAIL"
    return status, "屏幕 %dx%d, SetProcessDPIAware=%s" % (width, height, dpi_ok), {
        "width": width, "height": height, "dpi_aware": dpi_ok,
    }


def test_getpixel():
    import tkinter as tk
    root = tk.Tk()
    root.title("getpixel_probe")
    root.geometry("240x140+120+120")
    root.configure(bg="#2F6FEB")
    root.update()
    time.sleep(0.4)
    root.update()
    sx = root.winfo_rootx() + 120
    sy = root.winfo_rooty() + 70
    hdc = user32.GetDC(None)
    rounds = []
    try:
        for _ in range(3):
            started = time.perf_counter()
            pixels = []
            for row in range(5):
                for col in range(5):
                    pixels.append(gdi32.GetPixel(hdc, sx - 20 + col * 10, sy - 20 + row * 10))
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            rounds.append((elapsed_ms, pixels))
        offscreen = gdi32.GetPixel(hdc, 5000, 5000)
    finally:
        user32.ReleaseDC(None, hdc)
    root.destroy()

    first_pixels = rounds[0][1]
    ref = first_pixels[12]
    color = "#%02X%02X%02X" % (ref & 0xFF, (ref >> 8) & 0xFF, (ref >> 16) & 0xFF)
    all_equal = all(pixel == first_pixels[0] for _, pixels in rounds for pixel in pixels)
    times = [elapsed for elapsed, _ in rounds]
    avg_ms = sum(times) / len(times)
    ok = color == "#2F6FEB" and all_equal
    detail = "中心颜色=%s(期望#2F6FEB), 25点取色平均 %.1f ms/轮(%.2f ms/点), 屏外返回=0x%08X" % (
        color, avg_ms, avg_ms / 25.0, offscreen,
    )
    data = {
        "color": color,
        "expected": "#2F6FEB",
        "all_points_equal": all_equal,
        "ms_per_25_points": round(avg_ms, 2),
        "ms_per_point": round(avg_ms / 25.0, 3),
        "rounds_ms": [round(t, 2) for t in times],
        "offscreen_raw": "0x%08X" % offscreen,
        "offscreen_is_clr_invalid": offscreen == 0xFFFFFFFF,
    }
    return ("PASS" if ok else "FAIL"), detail, data


def test_layered_window():
    held = {}

    def wnd_proc(hwnd, msg, wparam, lparam):
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    proc = WNDPROC(wnd_proc)
    held["proc"] = proc
    hinst = kernel32.GetModuleHandleW(None)
    class_name = "M0LayeredProbe"
    wc = WNDCLASSEXW()
    wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
    wc.lpfnWndProc = proc
    wc.hInstance = hinst
    wc.lpszClassName = class_name
    atom = user32.RegisterClassExW(ctypes.byref(wc))
    if not atom:
        return "FAIL", "RegisterClassExW 失败，GetLastError=%d" % ctypes.get_last_error(), {}

    hwnd = user32.CreateWindowExW(
        WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_TRANSPARENT,
        class_name, "layered_probe", WS_POPUP | WS_VISIBLE,
        200, 200, 400, 300, None, None, hinst, None,
    )
    if not hwnd:
        err = ctypes.get_last_error()
        user32.UnregisterClassW(class_name, hinst)
        return "FAIL", "CreateWindowExW(WS_EX_LAYERED) 失败，GetLastError=%d" % err, {}

    set_ok = bool(user32.SetLayeredWindowAttributes(hwnd, 0, 128, LWA_ALPHA))
    style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & 0xFFFFFFFF
    visible = bool(user32.IsWindowVisible(hwnd))
    time.sleep(0.2)
    user32.DestroyWindow(hwnd)
    user32.UnregisterClassW(class_name, hinst)

    ok = set_ok and (style & WS_EX_LAYERED) != 0 and (style & WS_EX_TRANSPARENT) != 0 and visible
    detail = "SetLayeredWindowAttributes=%s, 扩展样式=0x%08X, 可见=%s（半透明合成效果无法在 Xvfb 下验证）" % (
        set_ok, style, visible,
    )
    return ("PASS" if ok else "FAIL"), detail, {
        "set_layered_ok": set_ok,
        "exstyle": "0x%08X" % style,
        "visible": visible,
        "note": "仅验证 API 与窗口样式，Aero 下的真实合成效果需 Win7 真机确认",
    }


class HookPump(threading.Thread):
    """在独立线程安装 WH_KEYBOARD_LL / WH_MOUSE_LL 并泵消息，记录回调收到的事件。"""

    def __init__(self):
        threading.Thread.__init__(self)
        self.daemon = True
        self.ready = threading.Event()
        self.stop_event = threading.Event()
        self.keyboard_events = []
        self.mouse_events = []
        self.error = None
        self._keyboard_proc = HOOKPROC(self._on_keyboard)
        self._mouse_proc = HOOKPROC(self._on_mouse)

    def _on_keyboard(self, code, wparam, lparam):
        if code == HC_ACTION:
            info = ctypes.cast(lparam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            self.keyboard_events.append({
                "vk": int(info.vkCode),
                "scan": int(info.scanCode),
                "flags": int(info.flags),
                "up": int(wparam) in (WM_KEYUP, WM_SYSKEYUP),
            })
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, code, wparam, lparam):
        if code == HC_ACTION:
            info = ctypes.cast(lparam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            self.mouse_events.append({
                "msg": int(wparam),
                "x": int(info.pt.x),
                "y": int(info.pt.y),
                "flags": int(info.flags),
            })
        return user32.CallNextHookEx(None, code, wparam, lparam)

    def run(self):
        message = MSG()
        # 先泵一次消息建立线程消息队列，否则全局钩子收不到回调
        user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)
        hook_module = kernel32.GetModuleHandleW(None)
        hook_keyboard = user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, ctypes.cast(self._keyboard_proc, ctypes.c_void_p), hook_module, 0)
        hook_mouse = user32.SetWindowsHookExW(
            WH_MOUSE_LL, ctypes.cast(self._mouse_proc, ctypes.c_void_p), hook_module, 0)
        if not hook_keyboard or not hook_mouse:
            self.error = "SetWindowsHookExW 失败: keyboard=%s mouse=%s GetLastError=%d" % (
                bool(hook_keyboard), bool(hook_mouse), ctypes.get_last_error(),
            )
            self.ready.set()
            if hook_keyboard:
                user32.UnhookWindowsHookEx(hook_keyboard)
            if hook_mouse:
                user32.UnhookWindowsHookEx(hook_mouse)
            return
        self.ready.set()
        while not self.stop_event.is_set():
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
                if message.message == 0x0012:  # WM_QUIT
                    self.stop_event.set()
                    break
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
            time.sleep(0.002)
        user32.UnhookWindowsHookEx(hook_keyboard)
        user32.UnhookWindowsHookEx(hook_mouse)


def test_hooks_injected():
    pump = HookPump()
    pump.start()
    if not pump.ready.wait(5):
        return "FAIL", "钩子线程未就绪", {}
    if pump.error:
        return "FAIL", pump.error, {}

    time.sleep(0.2)
    size = screen_size()
    send_inputs([key_input(VK_A), key_input(VK_A, up=True)])
    time.sleep(0.05)
    send_inputs([mouse_abs_input(300, 250, MOUSEEVENTF_MOVE, size)])
    time.sleep(0.05)
    send_inputs([mouse_abs_input(300, 250, MOUSEEVENTF_LEFTDOWN, size)])
    time.sleep(0.03)
    send_inputs([mouse_abs_input(300, 250, MOUSEEVENTF_LEFTUP, size)])

    deadline = time.time() + 2.0
    while time.time() < deadline:
        has_key = any(e["vk"] == VK_A for e in pump.keyboard_events)
        has_click = any(e["msg"] in (WM_LBUTTONDOWN, WM_LBUTTONUP) for e in pump.mouse_events)
        if has_key and has_click:
            break
        time.sleep(0.05)
    pump.stop_event.set()
    pump.join(2.0)

    key_a = [e for e in pump.keyboard_events if e["vk"] == VK_A]
    clicks = [e for e in pump.mouse_events if e["msg"] in (WM_LBUTTONDOWN, WM_LBUTTONUP)]
    moves = [e for e in pump.mouse_events if e["msg"] == WM_MOUSEMOVE]
    key_injected = [bool(e["flags"] & LLKHF_INJECTED) for e in key_a]
    click_injected = [bool(e["flags"] & LLMHF_INJECTED) for e in clicks]
    key_ok = len(key_a) >= 2 and all(key_injected)
    mouse_ok = len(clicks) >= 2 and all(click_injected)
    detail = "键盘事件 %d(注入标记 %s), 鼠标点击 %d(注入标记 %s), 鼠标移动 %d" % (
        len(key_a), key_injected, len(clicks), click_injected, len(moves),
    )
    data = {
        "keyboard_events": len(pump.keyboard_events),
        "key_a_events": len(key_a),
        "key_injected_flags": key_injected,
        "mouse_events": len(pump.mouse_events),
        "click_events": len(clicks),
        "click_injected_flags": click_injected,
        "move_events": len(moves),
    }
    return ("PASS" if key_ok and mouse_ok else "FAIL"), detail, data


def test_hotkey():
    hotkey_id = 0xA501
    registered = bool(user32.RegisterHotKey(None, hotkey_id, MOD_CONTROL | MOD_ALT, VK_F9))
    if not registered:
        return "FAIL", "RegisterHotKey(Ctrl+Alt+F9) 失败，GetLastError=%d" % ctypes.get_last_error(), {}
    got = False
    try:
        send_inputs([key_input(VK_CONTROL), key_input(VK_MENU)])
        time.sleep(0.05)
        send_inputs([key_input(VK_F9), key_input(VK_F9, up=True)])
        time.sleep(0.05)
        send_inputs([key_input(VK_MENU, up=True), key_input(VK_CONTROL, up=True)])
        message = MSG()
        deadline = time.time() + 2.0
        while time.time() < deadline and not got:
            while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, PM_REMOVE):
                if message.message == WM_HOTKEY and int(message.wParam) == hotkey_id:
                    got = True
            time.sleep(0.02)
    finally:
        user32.UnregisterHotKey(None, hotkey_id)
    detail = "Ctrl+Alt+F9 注册成功，%s" % ("收到 WM_HOTKEY" if got else "未收到 WM_HOTKEY")
    return ("PASS" if got else "FAIL"), detail, {"registered": True, "received": got}


def test_keyboard_ui():
    import tkinter as tk
    root = tk.Tk()
    root.title("keyboard_probe")
    root.geometry("360x160+260+200")
    root.attributes("-topmost", True)
    entry1 = tk.Entry(root, font=("Tahoma", 12))
    entry2 = tk.Entry(root, font=("Tahoma", 12))
    entry1.pack(fill="x", padx=10, pady=10)
    entry2.pack(fill="x", padx=10, pady=10)
    entry1.insert(0, "hello")
    seen_keys = []
    root.bind_all("<Key>", lambda event: seen_keys.append(event.keysym))
    root.update()
    time.sleep(0.4)
    root.update()
    size = screen_size()
    cx = entry1.winfo_rootx() + entry1.winfo_width() // 2
    cy = entry1.winfo_rooty() + entry1.winfo_height() // 2
    done = threading.Event()

    def worker():
        try:
            time.sleep(0.4)
            send_inputs([mouse_abs_input(cx, cy, MOUSEEVENTF_MOVE, size)])
            time.sleep(0.08)
            send_inputs([mouse_abs_input(cx, cy, MOUSEEVENTF_LEFTDOWN, size)])
            time.sleep(0.04)
            send_inputs([mouse_abs_input(cx, cy, MOUSEEVENTF_LEFTUP, size)])
            time.sleep(0.25)
            send_combo([VK_CONTROL], ord("A"))   # 全选
            time.sleep(0.15)
            send_combo([VK_CONTROL], ord("C"))   # 复制
            time.sleep(0.30)
            tap_key(VK_TAB)                      # 焦点移到第二个输入框
            time.sleep(0.25)
            send_combo([VK_CONTROL], ord("V"))   # 粘贴
            time.sleep(0.30)
            tap_key(VK_DOWN)
            time.sleep(0.12)
            tap_key(VK_UP)
        finally:
            time.sleep(0.35)
            done.set()

    thread = threading.Thread(target=worker)
    thread.daemon = True
    thread.start()
    deadline = time.time() + 8.0
    while not done.is_set() and time.time() < deadline:
        root.update()
        time.sleep(0.01)
    for _ in range(15):
        root.update()
        time.sleep(0.02)
    pasted = entry2.get()
    selected = bool(entry1.selection_present())
    focused = str(root.focus_get()) if root.focus_get() is not None else ""
    root.destroy()

    arrows_ok = ("Down" in seen_keys) and ("Up" in seen_keys)
    ok = pasted == "hello" and arrows_ok
    detail = "Ctrl+A/C → Tab → Ctrl+V 结果=%r, Ctrl+A 选中=%s, 焦点=%s, 观察按键=%s" % (
        pasted, selected, focused, seen_keys,
    )
    data = {
        "pasted": pasted,
        "expected": "hello",
        "ctrl_a_selected": selected,
        "focus_after_tab": focused,
        "seen_keys": seen_keys,
        "arrows_ok": arrows_ok,
    }
    return ("PASS" if ok else "FAIL"), detail, data


def test_mouse_ui():
    import tkinter as tk
    root = tk.Tk()
    root.title("mouse_probe")
    root.geometry("320x220+420+320")
    root.attributes("-topmost", True)
    canvas = tk.Canvas(root, bg="#FFFFFF", highlightthickness=0)
    canvas.pack(fill="both", expand=True)
    events = []
    canvas.bind("<Button-1>", lambda e: events.append(["down", e.x, e.y, e.x_root, e.y_root]))
    canvas.bind("<ButtonRelease-1>", lambda e: events.append(["up", e.x, e.y, e.x_root, e.y_root]))
    canvas.bind("<B1-Motion>", lambda e: events.append(["drag", e.x, e.y]))
    canvas.bind("<MouseWheel>", lambda e: events.append(["wheel", int(e.delta)]))
    root.update()
    time.sleep(0.4)
    root.update()
    left = root.winfo_rootx()
    top = root.winfo_rooty()
    width = root.winfo_width()
    height = root.winfo_height()
    cx = left + width // 2
    cy = top + height // 2
    size = screen_size()
    cursors = []
    done = threading.Event()

    def worker():
        try:
            time.sleep(0.4)
            send_inputs([mouse_abs_input(cx, cy, MOUSEEVENTF_MOVE, size)])
            time.sleep(0.12)
            point = POINT()
            user32.GetCursorPos(ctypes.byref(point))
            cursors.append((point.x, point.y))
            send_inputs([mouse_abs_input(cx, cy, MOUSEEVENTF_LEFTDOWN, size)])
            time.sleep(0.05)
            send_inputs([mouse_abs_input(cx, cy, MOUSEEVENTF_LEFTUP, size)])
            time.sleep(0.2)
            # 拖拽：窗口左下到右上
            x1, y1 = left + 60, top + height - 40
            x2, y2 = left + width - 60, top + 40
            send_inputs([mouse_abs_input(x1, y1, MOUSEEVENTF_MOVE, size)])
            time.sleep(0.08)
            send_inputs([mouse_abs_input(x1, y1, MOUSEEVENTF_LEFTDOWN, size)])
            time.sleep(0.05)
            for step in range(1, 6):
                send_inputs([mouse_abs_input(
                    x1 + (x2 - x1) * step // 5, y1 + (y2 - y1) * step // 5, MOUSEEVENTF_MOVE, size)])
                time.sleep(0.03)
            send_inputs([mouse_abs_input(x2, y2, MOUSEEVENTF_LEFTUP, size)])
            time.sleep(0.2)
            # 滚轮：向上一格、向下一格
            for delta in (120, -120):
                item = INPUT()
                item.type = INPUT_MOUSE
                item.mi = MOUSEINPUT(
                    dx=0, dy=0, mouseData=delta & 0xFFFFFFFF,
                    dwFlags=MOUSEEVENTF_WHEEL, time=0, dwExtraInfo=0,
                )
                send_inputs([item])
                time.sleep(0.1)
        finally:
            time.sleep(0.3)
            done.set()

    thread = threading.Thread(target=worker)
    thread.daemon = True
    thread.start()
    deadline = time.time() + 9.0
    while not done.is_set() and time.time() < deadline:
        root.update()
        time.sleep(0.01)
    for _ in range(15):
        root.update()
        time.sleep(0.02)
    root.destroy()

    downs = [e for e in events if e[0] == "down"]
    ups = [e for e in events if e[0] == "up"]
    drags = [e for e in events if e[0] == "drag"]
    wheels = [e for e in events if e[0] == "wheel"]
    click_ok = bool(downs) and abs(downs[0][3] - cx) <= 2 and abs(downs[0][4] - cy) <= 2
    cursor_ok = bool(cursors) and abs(cursors[0][0] - cx) <= 2 and abs(cursors[0][1] - cy) <= 2
    drag_ok = len(drags) >= 1 and len(ups) >= 2
    wheel_ok = len(wheels) >= 2
    ok = click_ok and cursor_ok and drag_ok and wheel_ok
    detail = "点击命中=%s, 光标位置=%s(期望%d,%d), 拖拽事件=%d, 抬起=%d, 滚轮=%s" % (
        click_ok, cursors, cx, cy, len(drags), len(ups), [w[1] for w in wheels],
    )
    data = {
        "click_ok": click_ok,
        "click_event": downs[0] if downs else None,
        "expected_root_point": [cx, cy],
        "cursor_positions": cursors,
        "cursor_ok": cursor_ok,
        "drag_events": len(drags),
        "up_events": len(ups),
        "wheel_deltas": [w[1] for w in wheels],
        "all_events": events[:30],
    }
    return ("PASS" if ok else "FAIL"), detail, data


def test_pyinstaller_exe():
    try:
        import PyInstaller
    except ImportError:
        return "SKIP", "当前 Python 未安装 PyInstaller，跳过打包测试", {}
    probe_dir = os.path.dirname(os.path.abspath(__file__))
    hello_source = os.path.join(probe_dir, "hello_tk.py")
    # 放在用户临时目录，方便把探针拷到真实 Win7 上直接运行（不需要管理员权限写 C 盘根目录）
    work_root = os.path.join(tempfile.gettempdir(), "m0_build")
    shutil.rmtree(work_root, ignore_errors=True)
    dist_dir = os.path.join(work_root, "dist")
    build_dir = os.path.join(work_root, "build")
    spec_dir = os.path.join(work_root, "spec")
    for path in (dist_dir, build_dir, spec_dir):
        os.makedirs(path)

    started = time.time()
    command = [
        sys.executable, "-m", "PyInstaller",
        "--onefile", "--noconsole", "--noupx", "--noconfirm", "--clean",
        "--distpath", dist_dir, "--workpath", build_dir, "--specpath", spec_dir,
        "--name", "hello_probe", hello_source,
    ]
    proc = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    build_seconds = time.time() - started
    output = proc.stdout.decode("utf-8", "replace")
    exe_path = os.path.join(dist_dir, "hello_probe.exe")
    if proc.returncode != 0 or not os.path.exists(exe_path):
        return "FAIL", "PyInstaller 构建失败 rc=%d" % proc.returncode, {
            "pyinstaller_version": PyInstaller.__version__,
            "output_tail": output[-3000:],
        }

    result_file = os.path.join(work_root, "hello_result.txt")
    started = time.time()
    run = subprocess.run([exe_path, result_file], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=120)
    run_seconds = time.time() - started
    content = ""
    if os.path.exists(result_file):
        with open(result_file, "r", encoding="utf-8") as handle:
            content = handle.read()
    size_mb = os.path.getsize(exe_path) / (1024.0 * 1024.0)
    ok = run.returncode == 0 and content.startswith("ok 3.8") and "color=#2F6FEB" in content
    detail = "PyInstaller %s 打包 %.1fMB，构建 %.1fs，exe 启动+自检 %.1fs，结果=%r" % (
        PyInstaller.__version__, size_mb, build_seconds, run_seconds, content,
    )
    data = {
        "pyinstaller_version": PyInstaller.__version__,
        "build_seconds": round(build_seconds, 1),
        "run_seconds": round(run_seconds, 1),
        "exe_mb": round(size_mb, 2),
        "exe_result": content,
        "returncode": run.returncode,
        "output_tail": output[-800:],
    }
    return ("PASS" if ok else "FAIL"), detail, data


def main():
    output_json = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        tempfile.gettempdir(), "m0_probe_result.json")
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass
    tests = [
        ("python_env", test_python_env),
        ("screen", test_screen),
        ("getpixel", test_getpixel),
        ("layered_window", test_layered_window),
        ("hooks_injected", test_hooks_injected),
        ("hotkey", test_hotkey),
        ("keyboard_ui", test_keyboard_ui),
        ("mouse_ui", test_mouse_ui),
        ("pyinstaller_exe", test_pyinstaller_exe),
    ]
    for name, func in tests:
        print("---- %s ----" % name, flush=True)
        run_test(name, func)

    passed = sum(1 for item in RESULTS if item["status"] == "PASS")
    failed = sum(1 for item in RESULTS if item["status"] == "FAIL")
    skipped = sum(1 for item in RESULTS if item["status"] == "SKIP")
    summary = {
        "passed": passed, "failed": failed, "skipped": skipped,
        "total": len(RESULTS), "results": RESULTS,
    }
    try:
        with open(output_json, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, ensure_ascii=False, indent=2)
        print("结果文件: %s" % output_json, flush=True)
    except Exception as exc:
        print("写结果文件失败: %s" % exc, flush=True)
    print("===M0_JSON===")
    print(json.dumps(summary, ensure_ascii=False))
    print("===M0_SUMMARY=== %d 通过，%d 失败，%d 跳过（共 %d 项）" % (
        passed, failed, skipped, len(RESULTS)))
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
