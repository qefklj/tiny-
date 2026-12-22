# -*- coding: utf-8 -*-
"""动作流回放：8 种步骤、倍速、循环、中止与日志。"""
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional, Tuple

import display
import model
import vision
import winapi

_BUTTON_FLAGS = {
    "left": (winapi.MOUSEEVENTF_LEFTDOWN, winapi.MOUSEEVENTF_LEFTUP),
    "right": (winapi.MOUSEEVENTF_RIGHTDOWN, winapi.MOUSEEVENTF_RIGHTUP),
    "middle": (winapi.MOUSEEVENTF_MIDDLEDOWN, winapi.MOUSEEVENTF_MIDDLEUP),
}
# 双击两组的间隔：足够让 Tk 识别为双击，又不至于超过系统双击时间
_DOUBLE_CLICK_GAP_S = 0.05


@dataclass
class PlayResult:
    status: str
    executed_loops: int
    total_steps: int
    error: Optional[str] = None
    failed_step: Optional[int] = None
    elapsed_ms: float = 0.0


def _notify(logger, on_step, index, step_type, elapsed_ms, result, extra):
    # 日志/回调异常不能中断回放
    if logger is not None:
        try:
            logger.step(index + 1, step_type, elapsed_ms, result, extra)
        except Exception:
            pass
    if on_step is not None:
        try:
            on_step(index, step_type, result, elapsed_ms, extra)
        except Exception:
            pass


def _button_flags(button: str) -> Tuple[int, int]:
    flags = _BUTTON_FLAGS.get(button)
    if flags is None:
        raise ValueError("不支持的鼠标按键：%s" % (button,))
    return flags


def _send_mouse(flags: int, x: int, y: int, screen_size: Tuple[int, int]) -> None:
    winapi.send_inputs([winapi.mouse_abs_input(int(x), int(y), flags, screen_size)])


def _release_button_quietly(flags: int, x: int, y: int, screen_size: Tuple[int, int]) -> None:
    # 异常/中止路径补发抬起；补发失败不能掩盖原始错误
    try:
        _send_mouse(flags, x, y, screen_size)
    except Exception:
        pass


def _do_mouse_move(step, screen_size):
    x = int(step.get("x", 0))
    y = int(step.get("y", 0))
    _send_mouse(winapi.MOUSEEVENTF_MOVE, x, y, screen_size)
    return "OK", "", ""


def _step_modifier_vks(step) -> list:
    """步骤的 modifiers 字段转修饰键 vk 列表；空/缺省返回空列表。"""
    spec = step.get("modifiers")
    if not spec:
        return []
    return winapi.parse_modifiers(spec)


def _press_modifiers(vks) -> None:
    if vks:
        winapi.send_inputs([winapi.key_input(vk, up=False) for vk in vks])


def _release_modifiers_quietly(vks) -> None:
    # 异常/中止路径补发修饰键抬起；补发失败不能掩盖原始错误
    if not vks:
        return
    try:
        winapi.send_inputs([winapi.key_input(vk, up=True) for vk in reversed(vks)])
    except Exception:
        pass


def _do_click(step, stop_event, screen_size):
    modifier_vks = _step_modifier_vks(step)
    if "x" in step and "y" in step:
        x = int(step["x"])
        y = int(step["y"])
        _send_mouse(winapi.MOUSEEVENTF_MOVE, x, y, screen_size)
    else:
        # 省略 x,y 时在当前光标位置点击
        cursor = winapi.get_cursor_pos()
        x, y = int(cursor[0]), int(cursor[1])
    button = step.get("button", "left")
    down_flag, up_flag = _button_flags(button)
    count = int(step.get("count", 1))
    if stop_event.is_set():
        return "ABORTED", "", ""
    if modifier_vks:
        try:
            _press_modifiers(modifier_vks)
        except Exception:
            _release_modifiers_quietly(modifier_vks)
            raise
    try:
        for index in range(count):
            if stop_event.is_set():
                return "ABORTED", "", ""
            _send_mouse(down_flag, x, y, screen_size)
            if stop_event.is_set():
                _release_button_quietly(up_flag, x, y, screen_size)
                return "ABORTED", "", ""
            try:
                _send_mouse(up_flag, x, y, screen_size)
            except Exception:
                _release_button_quietly(up_flag, x, y, screen_size)
                raise
            if index + 1 < count and stop_event.wait(_DOUBLE_CLICK_GAP_S):
                _release_button_quietly(up_flag, x, y, screen_size)
                return "ABORTED", "", ""
    finally:
        _release_modifiers_quietly(modifier_vks)
    return "OK", "", ""


def _do_drag(step, stop_event, speed, screen_size):
    start_x = int(step.get("x", 0))
    start_y = int(step.get("y", 0))
    end_x = int(step.get("to_x", 0))
    end_y = int(step.get("to_y", 0))
    button = step.get("button", "left")
    duration_ms = float(step.get("duration_ms", 300))
    down_flag, up_flag = _button_flags(button)
    modifier_vks = _step_modifier_vks(step)
    _send_mouse(winapi.MOUSEEVENTF_MOVE, start_x, start_y, screen_size)
    if stop_event.is_set():
        return "ABORTED", "", ""
    if modifier_vks:
        try:
            _press_modifiers(modifier_vks)
        except Exception:
            _release_modifiers_quietly(modifier_vks)
            raise
    current_x, current_y = start_x, start_y
    try:
        _send_mouse(down_flag, start_x, start_y, screen_size)
        if duration_ms > 0:
            scaled_ms = duration_ms / speed
            step_count = max(1, int(round(scaled_ms / 10.0)))
            interval_s = scaled_ms / step_count / 1000.0
            for index in range(1, step_count + 1):
                if stop_event.is_set():
                    _release_button_quietly(up_flag, current_x, current_y, screen_size)
                    return "ABORTED", "", ""
                progress = index / float(step_count)
                current_x = int(round(start_x + (end_x - start_x) * progress))
                current_y = int(round(start_y + (end_y - start_y) * progress))
                _send_mouse(winapi.MOUSEEVENTF_MOVE, current_x, current_y, screen_size)
                if stop_event.wait(interval_s):
                    _release_button_quietly(up_flag, current_x, current_y, screen_size)
                    return "ABORTED", "", ""
        _send_mouse(winapi.MOUSEEVENTF_MOVE, end_x, end_y, screen_size)
        _send_mouse(up_flag, end_x, end_y, screen_size)
    except Exception:
        _release_button_quietly(up_flag, current_x, current_y, screen_size)
        raise
    finally:
        _release_modifiers_quietly(modifier_vks)
    return "OK", "", ""


def _do_scroll(step):
    dy = int(step.get("dy", 1))
    if dy != 0:
        winapi.send_inputs([winapi.mouse_wheel_input(int(dy * 120))])
    return "OK", "", ""


def _do_key(step):
    keys = step.get("keys", "enter")
    action = step.get("action", "press")
    winapi.send_key_combo(keys, action)
    return "OK", "", ""


def _do_text(step):
    text = step.get("text", "")
    winapi.send_text(text)
    return "OK", "", ""


def _do_sleep(step, stop_event, speed):
    ms = float(step.get("ms", 100))
    if stop_event.wait(max(0.0, ms) / speed / 1000.0):
        return "ABORTED", "", ""
    return "OK", "", ""


def _do_wait_region(step, stop_event):
    outcome = vision.wait_for_region(step, stop_event)
    last_eval = outcome.last_eval
    hit_count = last_eval.hit_count if last_eval is not None else 0
    ratio = last_eval.ratio if last_eval is not None else 0.0
    extra = "匹配 %d/25=%.2f 尝试 %d" % (hit_count, ratio, outcome.attempts)
    if outcome.status == "matched":
        return "OK", extra, ""
    if outcome.status == "aborted":
        return "ABORTED", "", ""
    if outcome.status == "timeout":
        on_timeout = model.wait_params(step)["on_timeout"]
        if on_timeout == "continue":
            return "TIMEOUT_CONTINUE", extra, ""
        return "TIMEOUT", extra, "最后匹配 %d/25=%.2f" % (hit_count, ratio)
    raise RuntimeError("未知的等待结果状态：%s" % (outcome.status,))


def _execute_step(step, step_type, stop_event, speed, screen_size):
    """执行单个步骤，返回 (result, extra, fail_detail)。result 见契约取值。"""
    if step_type == "mouse_move":
        return _do_mouse_move(step, screen_size)
    if step_type == "click":
        return _do_click(step, stop_event, screen_size)
    if step_type == "drag":
        return _do_drag(step, stop_event, speed, screen_size)
    if step_type == "scroll":
        return _do_scroll(step)
    if step_type == "key":
        return _do_key(step)
    if step_type == "text":
        return _do_text(step)
    if step_type == "sleep":
        return _do_sleep(step, stop_event, speed)
    if step_type == "wait_region":
        return _do_wait_region(step, stop_event)
    raise ValueError("未知的步骤类型：%s" % (step_type,))


def play_flow(
    flow: Dict[str, Any],
    stop_event,
    logger=None,
    on_step: Optional[Callable[[int, str, str, float, str], None]] = None,
    start_index: int = 0,
    on_loop: Optional[Callable[[int], None]] = None,
) -> PlayResult:
    """按动作流执行回放；可在任意线程调用，不直接操作 tkinter。"""
    steps = flow.get("steps", []) or []
    total_steps = len(steps)
    settings = model.get_settings(flow)
    speed = float(settings["speed"])
    loops = int(settings["loops"])
    loop_interval_ms = float(settings["loop_interval_ms"])
    screen_size = winapi.get_screen_size()
    started = time.monotonic()
    executed_loops = 0
    first_index = max(0, int(start_index))

    def elapsed_since_start() -> float:
        return (time.monotonic() - started) * 1000.0

    def aborted_result() -> PlayResult:
        return PlayResult(
            status="aborted",
            executed_loops=executed_loops,
            total_steps=total_steps,
            elapsed_ms=elapsed_since_start(),
        )

    while loops == 0 or executed_loops < loops:
        if stop_event.is_set():
            return aborted_result()
        for index in range(first_index, total_steps):
            step = steps[index]
            step_type = str(step.get("type", ""))
            if stop_event.is_set():
                return aborted_result()
            if not model.is_enabled(step):
                # 禁用步骤不等待 delay，也不执行任何输入
                _notify(logger, on_step, index, step_type, 0.0, "SKIP", "")
                continue
            step_start = time.monotonic()
            delay_ms = model.get_delay_ms(step)
            if delay_ms > 0 and stop_event.wait(delay_ms / speed / 1000.0):
                elapsed_ms = (time.monotonic() - step_start) * 1000.0
                _notify(logger, on_step, index, step_type, elapsed_ms, "ABORTED", "")
                return aborted_result()
            if stop_event.is_set():
                elapsed_ms = (time.monotonic() - step_start) * 1000.0
                _notify(logger, on_step, index, step_type, elapsed_ms, "ABORTED", "")
                return aborted_result()
            try:
                result, extra, fail_detail = _execute_step(
                    step, step_type, stop_event, speed, screen_size
                )
            except Exception as exc:
                elapsed_ms = (time.monotonic() - step_start) * 1000.0
                message = str(exc)
                _notify(logger, on_step, index, step_type, elapsed_ms, "ERROR", message)
                return PlayResult(
                    status="failed",
                    executed_loops=executed_loops,
                    total_steps=total_steps,
                    error="第 %d 步（%s）执行失败：%s"
                    % (index + 1, display.step_type_label(step_type), message),
                    failed_step=index,
                    elapsed_ms=elapsed_since_start(),
                )
            elapsed_ms = (time.monotonic() - step_start) * 1000.0
            _notify(logger, on_step, index, step_type, elapsed_ms, result, extra)
            if result == "ABORTED":
                return aborted_result()
            if result == "TIMEOUT":
                return PlayResult(
                    status="failed",
                    executed_loops=executed_loops,
                    total_steps=total_steps,
                    error="第 %d 步（%s）超时（%s）"
                    % (index + 1, display.step_type_label(step_type), fail_detail),
                    failed_step=index,
                    elapsed_ms=elapsed_since_start(),
                )
            # OK / SKIP / TIMEOUT_CONTINUE 继续下一步
        executed_loops += 1
        if on_loop is not None:
            # 轮次回调只用于界面进度，异常不能影响回放
            try:
                on_loop(executed_loops)
            except Exception:
                pass
        if loops != 0 and executed_loops >= loops:
            break
        interval_s = max(0.0, loop_interval_ms) / speed / 1000.0
        if stop_event.wait(interval_s):
            return aborted_result()
    return PlayResult(
        status="completed",
        executed_loops=executed_loops,
        total_steps=total_steps,
        elapsed_ms=elapsed_since_start(),
    )
