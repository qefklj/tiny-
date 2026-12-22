# -*- coding: utf-8 -*-
"""Win32 API 的 ctypes 封装。

除本模块外，其它模块不得直接使用 ctypes.windll / WinDLL。
所有 Win32 函数都显式声明 argtypes/restype，保证 64 位下句柄与指针不被截断；
导入本模块不创建窗口、不注册热键、不弹窗。
"""
import ctypes
import ctypes.wintypes as wt
import sys
import threading
import time
from typing import Iterable, List, Optional, Sequence, Tuple

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---------- 类型别名与常量 ----------
ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t
LRESULT = LONG_PTR
WPARAM = ULONG_PTR
LPARAM = LONG_PTR

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_ABSOLUTE = 0x8000
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
LLKHF_INJECTED = 0x00000010
LLMHF_INJECTED = 0x00000001
LLKHF_EXTENDED = 0x00000001
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_LWIN = 0x5B
VK_RWIN = 0x5C

# 以下为内部/辅助常量，供修饰键家族与扩展键判断使用
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
VK_LMENU = 0xA4
VK_RMENU = 0xA5
PM_REMOVE = 0x0001
HC_ACTION = 0
WM_CHAR = 0x0102

EXTENDED_VKS = set(
    list(range(0x21, 0x29))
    + [0x2D, 0x2E, 0xA3, 0xA5, 0x5B, 0x5C, 0x90]
)


# ---------- 结构体 ----------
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


class GUITHREADINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("flags", wt.DWORD),
        ("hwndActive", ctypes.c_void_p),
        ("hwndFocus", ctypes.c_void_p),
        ("hwndCapture", ctypes.c_void_p),
        ("hwndMenuOwner", ctypes.c_void_p),
        ("hwndMoveSize", ctypes.c_void_p),
        ("hwndCaret", ctypes.c_void_p),
        ("rcCaret", wt.RECT),
    ]


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wt.DWORD),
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
    _fields_ = [
        ("uMsg", wt.DWORD),
        ("wParamL", wt.WORD),
        ("wParamH", wt.WORD),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wt.DWORD),
        ("u", INPUT_UNION),
    ]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_void_p, wt.UINT, WPARAM, LPARAM)


# ---------- 显式声明 argtypes / restype ----------
user32.SetProcessDPIAware.argtypes = []
user32.SetProcessDPIAware.restype = wt.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.GetCursorPos.restype = wt.BOOL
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
user32.GetDoubleClickTime.argtypes = []
user32.GetDoubleClickTime.restype = wt.UINT
user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, wt.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wt.BOOL
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, WPARAM, LPARAM]
user32.CallNextHookEx.restype = LRESULT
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
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, WPARAM, LPARAM]
user32.PostThreadMessageW.restype = wt.BOOL
user32.GetForegroundWindow.argtypes = []
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.GetGUIThreadInfo.argtypes = [wt.DWORD, ctypes.POINTER(GUITHREADINFO)]
user32.GetGUIThreadInfo.restype = wt.BOOL
user32.GetClassNameW.argtypes = [ctypes.c_void_p, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.restype = ctypes.c_int
user32.PostMessageW.argtypes = [ctypes.c_void_p, wt.UINT, WPARAM, LPARAM]
user32.PostMessageW.restype = wt.BOOL
kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
kernel32.GetModuleHandleW.restype = ctypes.c_void_p
kernel32.GetCurrentThreadId.argtypes = []
kernel32.GetCurrentThreadId.restype = wt.DWORD


# ---------- 键盘表 ----------
KEY_NAME_TO_VK = {}
for _letter in "abcdefghijklmnopqrstuvwxyz":
    KEY_NAME_TO_VK[_letter] = ord(_letter.upper())
for _digit in "0123456789":
    KEY_NAME_TO_VK[_digit] = ord(_digit)
for _number in range(1, 25):
    KEY_NAME_TO_VK["f%d" % _number] = 0x70 + (_number - 1)
KEY_NAME_TO_VK.update({
    "enter": 0x0D,
    "tab": 0x09,
    "esc": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "insert": 0x2D,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "-": 0xBD,
    "=": 0xBB,
    ",": 0xBC,
    ".": 0xBE,
    "/": 0xBF,
    ";": 0xBA,
    "'": 0xDE,
    "[": 0xDB,
    "]": 0xDD,
    "\\": 0xDC,
    "`": 0xC0,
})

_KEY_ALIASES = {
    "return": "enter",
    "escape": "esc",
    "del": "delete",
    "ins": "insert",
    "pgup": "pageup",
    "pgdn": "pagedown",
}
for _alias, _canonical in _KEY_ALIASES.items():
    KEY_NAME_TO_VK[_alias] = KEY_NAME_TO_VK[_canonical]

VK_TO_KEY_NAME = {}
for _name, _vk in KEY_NAME_TO_VK.items():
    if _name in _KEY_ALIASES:
        continue
    VK_TO_KEY_NAME.setdefault(_vk, _name)

MODIFIER_NAME_TO_VK = {
    "ctrl": VK_CONTROL,
    "control": VK_CONTROL,
    "alt": VK_MENU,
    "shift": VK_SHIFT,
    "win": VK_LWIN,
    "windows": VK_LWIN,
}

MODIFIER_FAMILY = {
    VK_SHIFT: "shift",
    VK_LSHIFT: "shift",
    VK_RSHIFT: "shift",
    VK_CONTROL: "ctrl",
    VK_LCONTROL: "ctrl",
    VK_RCONTROL: "ctrl",
    VK_MENU: "alt",
    VK_LMENU: "alt",
    VK_RMENU: "alt",
    VK_LWIN: "win",
    VK_RWIN: "win",
}

_MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")


# ---------- 基础函数 ----------
def set_dpi_aware() -> bool:
    return bool(user32.SetProcessDPIAware())


def get_screen_size() -> Tuple[int, int]:
    return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))


def get_cursor_pos() -> Tuple[int, int]:
    point = POINT()
    if not user32.GetCursorPos(ctypes.byref(point)):
        return 0, 0
    return int(point.x), int(point.y)


def get_pixels(points: Iterable[Tuple[int, int]]) -> List[int]:
    point_list = list(points)
    if not point_list:
        return []
    hdc = user32.GetDC(None)
    if not hdc:
        return [0xFFFFFFFF] * len(point_list)
    try:
        return [int(gdi32.GetPixel(hdc, int(x), int(y))) for x, y in point_list]
    finally:
        user32.ReleaseDC(None, hdc)


def get_double_click_time() -> int:
    return int(user32.GetDoubleClickTime())


def send_inputs(items: List[INPUT]) -> None:
    count = len(items)
    if count == 0:
        return
    array = (INPUT * count)(*items)
    sent = int(user32.SendInput(count, array, ctypes.sizeof(INPUT)))
    if sent != count:
        error_code = ctypes.get_last_error()
        raise OSError(
            "SendInput 发送 %d/%d 个输入事件失败，GetLastError=%d"
            % (sent, count, error_code)
        )


def key_input(vk: int, up: bool = False, extended: bool = False) -> INPUT:
    vk = int(vk)
    scan = int(user32.MapVirtualKeyW(vk, 0))
    flags = 0
    if extended or vk in EXTENDED_VKS:
        flags |= KEYEVENTF_EXTENDEDKEY
    if up:
        flags |= KEYEVENTF_KEYUP
    item = INPUT()
    item.type = INPUT_KEYBOARD
    item.ki = KEYBDINPUT(wVk=vk, wScan=scan, dwFlags=flags, time=0, dwExtraInfo=0)
    return item


def mouse_abs_input(
    x: int, y: int, flags: int, screen_size: Tuple[int, int]
) -> INPUT:
    width, height = int(screen_size[0]), int(screen_size[1])
    nx = int(round(x * 65535.0 / max(width - 1, 1)))
    ny = int(round(y * 65535.0 / max(height - 1, 1)))
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi = MOUSEINPUT(
        dx=nx,
        dy=ny,
        mouseData=0,
        dwFlags=int(flags) | MOUSEEVENTF_ABSOLUTE,
        time=0,
        dwExtraInfo=0,
    )
    return item


def mouse_wheel_input(delta: int) -> INPUT:
    item = INPUT()
    item.type = INPUT_MOUSE
    item.mi = MOUSEINPUT(
        dx=0,
        dy=0,
        mouseData=int(delta) & 0xFFFFFFFF,
        dwFlags=MOUSEEVENTF_WHEEL,
        time=0,
        dwExtraInfo=0,
    )
    return item


# ---------- 按键组合解析/格式化 ----------
def parse_key_combo(keys_spec: str) -> Tuple[List[int], int]:
    def fail():
        raise ValueError("无法识别的按键组合: %s" % keys_spec)

    if not isinstance(keys_spec, str):
        fail()
    raw = keys_spec.strip()
    if not raw:
        fail()
    parts = [part.strip().lower() for part in raw.split("+")]
    if any(not part for part in parts):
        fail()
    modifiers = []
    main_vk = None
    for part in parts:
        if part in MODIFIER_NAME_TO_VK:
            # 修饰键必须写在主键之前，否则属于顺序错误
            if main_vk is not None:
                fail()
            vk = MODIFIER_NAME_TO_VK[part]
            if vk not in modifiers:
                modifiers.append(vk)
            continue
        if main_vk is not None:
            fail()
        if part not in KEY_NAME_TO_VK:
            fail()
        main_vk = KEY_NAME_TO_VK[part]
    if main_vk is None:
        fail()
    return modifiers, main_vk


def format_key_combo(modifier_vks: Sequence[int], vk: int) -> Optional[str]:
    name = VK_TO_KEY_NAME.get(int(vk))
    if name is None:
        return None
    families = set()
    for modifier_vk in modifier_vks or ():
        family = MODIFIER_FAMILY.get(int(modifier_vk))
        if family:
            families.add(family)
    parts = [family for family in _MODIFIER_ORDER if family in families]
    parts.append(name)
    return "+".join(parts)


def parse_modifiers(spec: str) -> List[int]:
    """把 "ctrl+shift" 解析为规范顺序的修饰键 vk 列表；空串返回 []。"""

    def fail():
        raise ValueError("无法识别的修饰键: %s" % spec)

    if spec is None:
        return []
    if not isinstance(spec, str):
        fail()
    raw = spec.strip()
    if not raw:
        return []
    parts = [part.strip().lower() for part in raw.split("+")]
    if any(not part for part in parts):
        fail()
    families = set()
    for part in parts:
        if part not in MODIFIER_NAME_TO_VK:
            fail()
        family = MODIFIER_FAMILY.get(MODIFIER_NAME_TO_VK[part])
        if not family:
            fail()
        families.add(family)
    return [MODIFIER_NAME_TO_VK[family] for family in _MODIFIER_ORDER if family in families]


def format_modifiers(modifier_vks: Sequence[int]) -> str:
    """把修饰键 vk 列表转成规范顺序、去重的 "ctrl+alt+shift+win" 子集字符串。"""
    families = set()
    for modifier_vk in modifier_vks or ():
        try:
            vk = int(modifier_vk)
        except (TypeError, ValueError):
            raise ValueError("无法识别的修饰键: %s" % (modifier_vk,)) from None
        family = MODIFIER_FAMILY.get(vk)
        if family is None:
            raise ValueError("无法识别的修饰键: %s" % (modifier_vk,))
        families.add(family)
    return "+".join(family for family in _MODIFIER_ORDER if family in families)


def parse_hotkey(combo: str) -> Tuple[int, int]:
    try:
        modifiers, vk = parse_key_combo(combo)
    except ValueError:
        raise ValueError("无法识别的热键: %s" % combo) from None
    mods = 0
    for modifier_vk in modifiers:
        family = MODIFIER_FAMILY.get(modifier_vk)
        if family == "ctrl":
            mods |= MOD_CONTROL
        elif family == "alt":
            mods |= MOD_ALT
        elif family == "shift":
            mods |= MOD_SHIFT
        elif family == "win":
            mods |= MOD_WIN
    return mods, vk


# ---------- 输入发送 ----------
def send_combo(modifiers: Sequence[int], vk: int, gap: float = 0.03) -> None:
    modifier_list = list(modifiers or ())
    if modifier_list:
        send_inputs([key_input(modifier_vk) for modifier_vk in modifier_list])
        time.sleep(gap)
    send_inputs([key_input(vk, up=False), key_input(vk, up=True)])
    time.sleep(gap)
    if modifier_list:
        send_inputs([key_input(modifier_vk, up=True) for modifier_vk in reversed(modifier_list)])


def send_key_combo(keys_spec: str, action: str = "press", gap: float = 0.03) -> None:
    if action not in ("press", "down", "up"):
        raise ValueError("无效的按键动作: %s" % action)
    modifiers, vk = parse_key_combo(keys_spec)
    if action == "press":
        send_combo(modifiers, vk, gap)
        return
    if action == "down":
        if modifiers:
            send_inputs([key_input(modifier_vk) for modifier_vk in modifiers])
            time.sleep(gap)
        send_inputs([key_input(vk, up=False)])
        return
    # action == "up"
    send_inputs([key_input(vk, up=True)])
    if modifiers:
        send_inputs([key_input(modifier_vk, up=True) for modifier_vk in reversed(modifiers)])


_ON_WINE = None


def _running_on_wine() -> bool:
    global _ON_WINE
    if _ON_WINE is None:
        try:
            ntdll = ctypes.WinDLL("ntdll")
            _ON_WINE = hasattr(ntdll, "wine_get_version")
        except OSError:
            _ON_WINE = False
    return _ON_WINE


def _get_focus_window() -> int:
    foreground = user32.GetForegroundWindow()
    if not foreground:
        return 0
    process_id = wt.DWORD()
    thread_id = user32.GetWindowThreadProcessId(foreground, ctypes.byref(process_id))
    if thread_id:
        info = GUITHREADINFO()
        info.cbSize = ctypes.sizeof(GUITHREADINFO)
        if user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)) and info.hwndFocus:
            return int(info.hwndFocus)
    return int(foreground)


def _window_class_name(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(128)
    length = user32.GetClassNameW(ctypes.c_void_p(hwnd), buffer, len(buffer))
    return buffer.value if length else ""


def _post_unicode_text(hwnd: int, text: str) -> None:
    data = text.encode("utf-16-le")
    units = [data[i] | (data[i + 1] << 8) for i in range(0, len(data), 2)]
    handle = ctypes.c_void_p(hwnd)
    for unit in units:
        user32.PostMessageW(handle, WM_CHAR, unit, 1)


def send_text(text: str) -> None:
    if not text:
        return
    # Wine 下 Tk 8.6.9 处理 VK_PACKET 时会把扫描码重投成普通 WM_KEYDOWN，
    # 导致大写字母、数字等被重复插入（如 "A" 变成 "Aa"）。真实 Windows 上
    # Tk 不会走这个分支，这里仅对 Wine + Tk 窗口改用 WM_CHAR 投递以保证文本一致。
    if _running_on_wine():
        focus_window = _get_focus_window()
        if focus_window and _window_class_name(focus_window).startswith("Tk"):
            _post_unicode_text(focus_window, text)
            return
    data = text.encode("utf-16-le")
    units = [data[i] | (data[i + 1] << 8) for i in range(0, len(data), 2)]
    batch_size = 100
    for start in range(0, len(units), batch_size):
        items = []
        for unit in units[start:start + batch_size]:
            down = INPUT()
            down.type = INPUT_KEYBOARD
            down.ki = KEYBDINPUT(
                wVk=0,
                wScan=unit,
                dwFlags=KEYEVENTF_UNICODE,
                time=0,
                dwExtraInfo=0,
            )
            up = INPUT()
            up.type = INPUT_KEYBOARD
            up.ki = KEYBDINPUT(
                wVk=0,
                wScan=unit,
                dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                time=0,
                dwExtraInfo=0,
            )
            items.append(down)
            items.append(up)
        send_inputs(items)


# ---------- 热键管理器 ----------
class HotkeyManager:
    """在独立线程注册全局热键，收到 WM_HOTKEY 时回调 on_hotkey(hotkey_id)。"""

    def __init__(self, on_hotkey, bindings):
        self._on_hotkey = on_hotkey
        self._bindings = dict(bindings or {})
        self.failed = []  # [(hotkey_id, combo, 原因)]
        self._thread = None
        self._thread_id = None
        self._ready = threading.Event()
        self._stop_event = threading.Event()
        self._registered = []

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self.failed = []
        self._ready = threading.Event()
        self._stop_event = threading.Event()
        self._registered = []
        self._thread_id = None
        thread = threading.Thread(target=self._run, name="HotkeyManager")
        thread.daemon = True
        self._thread = thread
        thread.start()
        # 必须等全部注册尝试完成，调用者才能读到 failed
        self._ready.wait(5.0)

    def stop(self, timeout: float = 1.5) -> None:
        self._stop_event.set()
        thread_id = self._thread_id
        thread = self._thread
        if thread_id is not None:
            post_quit_message(thread_id)
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout)

    def _run(self) -> None:
        try:
            self._thread_id = get_current_thread_id()
            create_thread_message_queue()
            for hotkey_id, combo in self._bindings.items():
                try:
                    mods, vk = parse_hotkey(combo)
                except ValueError as exc:
                    self.failed.append((hotkey_id, combo, str(exc)))
                    continue
                if user32.RegisterHotKey(None, int(hotkey_id), mods, vk):
                    self._registered.append(hotkey_id)
                else:
                    error_code = ctypes.get_last_error()
                    self.failed.append(
                        (hotkey_id, combo, "RegisterHotKey 失败（错误码 %d）" % error_code)
                    )
        finally:
            self._ready.set()
        try:
            while not self._stop_event.is_set():
                message = peek_message(True)
                if message is None:
                    time.sleep(0.005)
                    continue
                if message.message == WM_QUIT:
                    break
                if message.message == WM_HOTKEY:
                    try:
                        self._on_hotkey(int(message.wParam))
                    except Exception as exc:
                        try:
                            sys.stderr.write("热键回调异常: %s\n" % exc)
                        except Exception:
                            pass
                else:
                    translate_dispatch(message)
        finally:
            for hotkey_id in self._registered:
                user32.UnregisterHotKey(None, int(hotkey_id))
            self._registered = []


# ---------- 低级钩子/消息原语 ----------
def create_thread_message_queue() -> None:
    message = MSG()
    user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 0)


def set_windows_hook(hook_id: int, callback: HOOKPROC) -> int:
    module_handle = kernel32.GetModuleHandleW(None)
    hook = user32.SetWindowsHookExW(
        int(hook_id), ctypes.cast(callback, ctypes.c_void_p), module_handle, 0
    )
    return int(hook) if hook else 0


def unhook_windows_hook(hook: int) -> None:
    if hook:
        user32.UnhookWindowsHookEx(ctypes.c_void_p(int(hook)))


def call_next_hook(hook: int, code: int, wparam: int, lparam: int) -> int:
    handle = ctypes.c_void_p(int(hook)) if hook else None
    return int(user32.CallNextHookEx(handle, int(code), int(wparam), int(lparam)))


def peek_message(remove: bool = True) -> Optional[MSG]:
    message = MSG()
    flags = PM_REMOVE if remove else 0
    if user32.PeekMessageW(ctypes.byref(message), None, 0, 0, flags):
        return message
    return None


def translate_dispatch(message: MSG) -> None:
    user32.TranslateMessage(ctypes.byref(message))
    user32.DispatchMessageW(ctypes.byref(message))


def get_current_thread_id() -> int:
    return int(kernel32.GetCurrentThreadId())


def post_quit_message(thread_id: int) -> bool:
    return bool(user32.PostThreadMessageW(int(thread_id), WM_QUIT, 0, 0))
