# -*- coding: utf-8 -*-
"""回放期间的 Esc 保底退出：窗口内连按两次真实 Esc 即中止动作流。

只依赖 winapi 原语。钩子回调只做判定与线程安全操作（置位 Event、入队），
不碰 tkinter；始终调用 call_next_hook，Esc 照常放行给目标程序。
"""
import ctypes
import threading
import time
from typing import Callable, Optional

import winapi

VK_ESCAPE = winapi.VK_ESCAPE

_START_TIMEOUT_S = 3.0
_PUMP_IDLE_S = 0.002


class DoublePressJudge:
    """连按判定：窗口内两次真实 Esc 按下触发一次停止。"""

    def __init__(self, window_ms: int = 2000):
        try:
            self._window_s = max(0.0, float(window_ms) / 1000.0)
        except (TypeError, ValueError):
            self._window_s = 2.0
        self._last_press: Optional[float] = None
        self._is_down = False

    def feed(self, vk: int, is_key_down: bool, injected: bool, now: float) -> bool:
        """喂入一次键盘事件；now 为 time.monotonic() 秒，返回 True 表示本次按下触发停止。"""
        if injected:
            # 动作流自己注入的按键不算
            return False
        if int(vk) != VK_ESCAPE:
            return False
        if not is_key_down:
            self._is_down = False
            return False
        if self._is_down:
            # 长按自动重复不算新的一次按下
            return False
        self._is_down = True
        if self._last_press is not None and (now - self._last_press) <= self._window_s:
            # 触发后清空记录，必须重新按两次
            self._last_press = None
            return True
        self._last_press = now
        return False

    def reset(self) -> None:
        self._last_press = None
        self._is_down = False


class EscStopError(RuntimeError):
    """Esc 监视器无法启动（例如键盘钩子被安全软件拦截）。"""


class EscStopWatcher:
    """全局低级键盘钩子线程：只在回放期间安装，回放结束即卸载。"""

    def __init__(self, on_stop: Callable[[], None], window_ms: int = 2000):
        self._on_stop = on_stop
        self._judge = DoublePressJudge(window_ms)
        self._stop_event = threading.Event()
        self._triggered = threading.Event()
        self._ready = threading.Event()
        self._start_error: Optional[str] = None
        self._thread: Optional[threading.Thread] = None
        self._thread_id = 0
        self._hook = 0
        # 必须持有 HOOKPROC 引用，否则回调被回收后钩子会指向野指针
        self._proc = winapi.HOOKPROC(self._on_hook)

    @property
    def running(self) -> bool:
        thread = self._thread
        return thread is not None and thread.is_alive()

    def start(self) -> None:
        """安装钩子并启动消息泵；失败抛 EscStopError。"""
        if self.running:
            return
        self._stop_event.clear()
        self._triggered.clear()
        self._ready.clear()
        self._start_error = None
        thread = threading.Thread(target=self._run, name="EscStop", daemon=True)
        self._thread = thread
        thread.start()
        if not self._ready.wait(timeout=_START_TIMEOUT_S):
            self.stop()
            raise EscStopError("安装键盘钩子超时")
        if self._start_error is not None:
            self._thread = None
            raise EscStopError(self._start_error)

    def stop(self, timeout: float = 1.5) -> None:
        """请求线程退出并等待；重复调用安全。"""
        self._stop_event.set()
        thread = self._thread
        self._thread = None
        if thread is None:
            return
        if thread.is_alive() and self._thread_id:
            try:
                winapi.post_quit_message(self._thread_id)
            except Exception:
                pass
        if thread is not threading.current_thread():
            thread.join(timeout)

    def _run(self) -> None:
        try:
            winapi.create_thread_message_queue()
        except Exception as exc:
            self._start_error = "创建线程消息队列失败：%s" % exc
            self._ready.set()
            return
        try:
            self._thread_id = int(winapi.get_current_thread_id())
        except Exception:
            self._thread_id = 0
        hook = 0
        try:
            hook = int(winapi.set_windows_hook(winapi.WH_KEYBOARD_LL, self._proc) or 0)
        except Exception as exc:
            self._start_error = "安装键盘钩子失败：%s" % exc
        if not hook:
            if self._start_error is None:
                try:
                    error_code = int(ctypes.get_last_error())
                except Exception:
                    error_code = 0
                self._start_error = "安装键盘钩子失败（GetLastError=%d）" % error_code
            self._ready.set()
            return
        self._hook = hook
        self._ready.set()
        try:
            while not self._stop_event.is_set():
                try:
                    message = winapi.peek_message(True)
                    if message is None:
                        time.sleep(_PUMP_IDLE_S)
                        continue
                    if int(message.message) == winapi.WM_QUIT:
                        break
                    winapi.translate_dispatch(message)
                except Exception:
                    time.sleep(_PUMP_IDLE_S)
        finally:
            self._hook = 0
            try:
                winapi.unhook_windows_hook(hook)
            except Exception:
                pass

    def _on_hook(self, code, wparam, lparam):
        hook = self._hook
        try:
            if int(code) == winapi.HC_ACTION:
                message = int(wparam)
                if message in (winapi.WM_KEYDOWN, winapi.WM_SYSKEYDOWN):
                    is_key_down = True
                elif message in (winapi.WM_KEYUP, winapi.WM_SYSKEYUP):
                    is_key_down = False
                else:
                    is_key_down = None
                if is_key_down is not None:
                    info = ctypes.cast(
                        lparam, ctypes.POINTER(winapi.KBDLLHOOKSTRUCT)
                    ).contents
                    triggered = self._judge.feed(
                        int(info.vkCode),
                        is_key_down,
                        bool(int(info.flags) & winapi.LLKHF_INJECTED),
                        time.monotonic(),
                    )
                    if triggered and not self._triggered.is_set():
                        self._triggered.set()
                        try:
                            self._on_stop()
                        except Exception:
                            pass
        except Exception:
            # 钩子回调里的任何异常都不能影响按键放行
            pass
        return winapi.call_next_hook(hook, code, wparam, lparam)
