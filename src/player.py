# -*- coding: utf-8 -*-
"""动作流回放：步骤执行、倍速、循环、中止、日志与动作流间跳转。"""
import os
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


def _do_wait_conditions(step, stop_event):
    outcome = vision.wait_for_conditions(step, stop_event)
    conditions = step.get("conditions") if isinstance(step.get("conditions"), list) else []
    evaluations = outcome.last_evals or []
    satisfied = 0
    for index, condition in enumerate(conditions):
        evaluation = evaluations[index] if index < len(evaluations) else None
        if evaluation is None or not isinstance(condition, dict):
            continue
        try:
            mode = model.condition_params(condition)["mode"]
            if vision.condition_satisfied(evaluation, mode):
                satisfied += 1
        except Exception:
            pass
    extra = "满足 %d/%d 项 尝试 %d" % (satisfied, len(conditions), outcome.attempts)
    if outcome.status == "matched":
        return "OK", extra, ""
    if outcome.status == "aborted":
        return "ABORTED", "", ""
    if outcome.status == "timeout":
        on_timeout = model.multi_wait_params(step)["on_timeout"]
        detail = "最后满足 %d/%d 项" % (satisfied, len(conditions))
        if on_timeout == "continue":
            return "TIMEOUT_CONTINUE", extra, ""
        return "TIMEOUT", extra, detail
    raise RuntimeError("未知的等待结果状态：%s" % (outcome.status,))


def _do_stop_playback(step):
    return "STOPPED", "终止回放", ""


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
    if step_type == "wait_conditions":
        return _do_wait_conditions(step, stop_event)
    if step_type == "stop_playback":
        return _do_stop_playback(step)
    raise ValueError("未知的步骤类型：%s" % (step_type,))


def play_flow(
    flow: Dict[str, Any],
    stop_event,
    logger=None,
    on_step: Optional[Callable[[int, str, str, float, str], None]] = None,
    start_index: int = 0,
    on_loop: Optional[Callable[[int], None]] = None,
    base_dir: Optional[str] = None,
) -> PlayResult:
    """按动作流执行回放；可在任意线程调用，不直接操作 tkinter。

    使用显式帧栈而非递归：多条件等待的 call_flow 可反复/嵌套跳转到其他动作流，
    不限制跳转次数与深度，直到正常结束或被 stop_playback/停止事件终止。
    """
    started = time.monotonic()
    screen_size = winapi.get_screen_size()
    root_flow = flow if isinstance(flow, dict) else {}
    root_total_steps = len(root_flow.get("steps", []) or [])

    def make_frame(frame_flow, first_index, frame_base_dir, notify_step, on_loop_cb):
        frame_settings = model.get_settings(frame_flow)
        frame_steps = frame_flow.get("steps", []) or []
        first = max(0, int(first_index))
        return {
            "flow": frame_flow,
            "steps": frame_steps,
            "total_steps": len(frame_steps),
            "speed": float(frame_settings["speed"]),
            "loops": int(frame_settings["loops"]),
            "loop_interval_ms": float(frame_settings["loop_interval_ms"]),
            "base_dir": frame_base_dir,
            "first_index": first,
            "index": first,
            "executed_loops": 0,
            "notify_step": notify_step,
            "on_loop": on_loop_cb,
            "pending": None,
        }

    root_frame = make_frame(root_flow, start_index, base_dir, on_step, on_loop)
    frames = [root_frame]

    def elapsed_since_start() -> float:
        return (time.monotonic() - started) * 1000.0

    def root_result(status: str, error=None, failed_step=None) -> PlayResult:
        return PlayResult(
            status=status,
            executed_loops=root_frame["executed_loops"],
            total_steps=root_total_steps,
            error=error,
            failed_step=failed_step,
            elapsed_ms=elapsed_since_start(),
        )

    def notify_frame(frame, index, step_type, elapsed_ms, result, extra):
        _notify(logger, frame["notify_step"], index, step_type, elapsed_ms, result, extra)

    def log_info(message):
        if logger is None:
            return
        try:
            logger.info(message)
        except Exception:
            pass

    def unwind_error(error: str, failed_step: int) -> PlayResult:
        # 当前帧的失败步骤已通知；向上把每个等待子流程的父步骤记 ERROR 并逐层包装错误
        cur_error = error
        cur_failed = failed_step
        for ancestor in reversed(frames[:-1]):
            pending = ancestor.get("pending")
            if not pending:
                continue
            ancestor["pending"] = None
            elapsed = (time.monotonic() - pending["step_start"]) * 1000.0
            notify_frame(
                ancestor,
                pending["index"],
                pending["step_type"],
                elapsed,
                "ERROR",
                "调用动作流失败：%s" % cur_error,
            )
            cur_error = "第 %d 步（%s）调用动作流失败：%s" % (
                pending["index"] + 1,
                display.step_type_label(pending["step_type"]),
                cur_error,
            )
            cur_failed = pending["index"]
        return root_result("failed", error=cur_error, failed_step=cur_failed)

    def unwind_abort() -> PlayResult:
        for ancestor in reversed(frames):
            pending = ancestor.get("pending")
            if not pending:
                continue
            ancestor["pending"] = None
            elapsed = (time.monotonic() - pending["step_start"]) * 1000.0
            notify_frame(
                ancestor,
                pending["index"],
                pending["step_type"],
                elapsed,
                "ABORTED",
                "",
            )
        return root_result("aborted")

    def unwind_stop() -> PlayResult:
        for ancestor in reversed(frames):
            pending = ancestor.get("pending")
            if not pending:
                continue
            ancestor["pending"] = None
            elapsed = (time.monotonic() - pending["step_start"]) * 1000.0
            notify_frame(
                ancestor,
                pending["index"],
                pending["step_type"],
                elapsed,
                "STOPPED",
                "子动作流终止回放",
            )
        return root_result("stopped")

    while frames:
        frame = frames[-1]
        steps = frame["steps"]
        total_steps = frame["total_steps"]
        if stop_event.is_set():
            return unwind_abort()
        if frame["index"] >= total_steps:
            frame["executed_loops"] += 1
            if frame["on_loop"] is not None:
                # 轮次回调只用于界面进度，异常不能影响回放
                try:
                    frame["on_loop"](frame["executed_loops"])
                except Exception:
                    pass
            if frame["loops"] != 0 and frame["executed_loops"] >= frame["loops"]:
                finished = frames.pop()
                if not frames:
                    return root_result("completed")
                parent = frames[-1]
                pending = parent.get("pending")
                if pending is not None:
                    parent["pending"] = None
                    elapsed = (time.monotonic() - pending["step_start"]) * 1000.0
                    log_info(
                        "子动作流结束：%s（状态=completed，轮数=%d）"
                        % (pending["resolved"], finished["executed_loops"])
                    )
                    extra = pending["extra"]
                    child_summary = "已调用动作流 %s（%d 轮）" % (
                        pending["target_label"],
                        finished["executed_loops"],
                    )
                    extra = (extra + " " + child_summary).strip() if extra else child_summary
                    notify_frame(
                        parent,
                        pending["index"],
                        pending["step_type"],
                        elapsed,
                        "OK",
                        extra,
                    )
                continue
            interval_s = max(0.0, frame["loop_interval_ms"]) / frame["speed"] / 1000.0
            if stop_event.wait(interval_s):
                return unwind_abort()
            frame["index"] = frame["first_index"]
            continue

        index = frame["index"]
        step = steps[index]
        step_type = str(step.get("type", ""))
        if not model.is_enabled(step):
            # 禁用步骤不等待 delay，也不执行任何输入
            notify_frame(frame, index, step_type, 0.0, "SKIP", "")
            frame["index"] = index + 1
            continue
        step_start = time.monotonic()
        delay_ms = model.get_delay_ms(step)
        if delay_ms > 0 and stop_event.wait(delay_ms / frame["speed"] / 1000.0):
            elapsed_ms = (time.monotonic() - step_start) * 1000.0
            notify_frame(frame, index, step_type, elapsed_ms, "ABORTED", "")
            return unwind_abort()
        if stop_event.is_set():
            elapsed_ms = (time.monotonic() - step_start) * 1000.0
            notify_frame(frame, index, step_type, elapsed_ms, "ABORTED", "")
            return unwind_abort()
        try:
            result, extra, fail_detail = _execute_step(
                step, step_type, stop_event, frame["speed"], screen_size
            )
        except Exception as exc:
            elapsed_ms = (time.monotonic() - step_start) * 1000.0
            message = str(exc)
            notify_frame(frame, index, step_type, elapsed_ms, "ERROR", message)
            error = "第 %d 步（%s）执行失败：%s" % (
                index + 1,
                display.step_type_label(step_type),
                message,
            )
            return unwind_error(error, index)
        elapsed_ms = (time.monotonic() - step_start) * 1000.0
        if step_type == "wait_conditions" and result == "OK":
            action = model.multi_wait_params(step)
            if action["on_match"] == "call_flow":
                target_text = action["target_flow"]
                if isinstance(target_text, str):
                    target_text = target_text.strip()
                else:
                    target_text = ""
                if not target_text:
                    message = "调用动作流失败：未填写动作流路径"
                    notify_frame(frame, index, step_type, elapsed_ms, "ERROR", message)
                    error = "第 %d 步（%s）调用动作流失败：未填写动作流路径" % (
                        index + 1,
                        display.step_type_label(step_type),
                    )
                    return unwind_error(error, index)
                resolved = target_text
                if not os.path.isabs(resolved):
                    frame_base_dir = frame.get("base_dir")
                    if frame_base_dir:
                        resolved = os.path.join(frame_base_dir, resolved)
                resolved = os.path.abspath(resolved)
                try:
                    target_flow = model.load_flow(resolved)
                except Exception as exc:
                    message = "调用动作流失败：%s" % exc
                    notify_frame(frame, index, step_type, elapsed_ms, "ERROR", message)
                    error = "第 %d 步（%s）调用动作流失败：%s" % (
                        index + 1,
                        display.step_type_label(step_type),
                        exc,
                    )
                    return unwind_error(error, index)
                log_info("开始调用动作流：%s" % resolved)
                frame["pending"] = {
                    "index": index,
                    "step_type": step_type,
                    "step_start": step_start,
                    "extra": extra,
                    "target_label": os.path.basename(resolved) or resolved,
                    "resolved": resolved,
                }
                frame["index"] = index + 1
                frames.append(
                    make_frame(target_flow, 0, os.path.dirname(resolved), None, None)
                )
                continue
        notify_frame(frame, index, step_type, elapsed_ms, result, extra)
        frame["index"] = index + 1
        if result == "ABORTED":
            return unwind_abort()
        if result == "STOPPED":
            return unwind_stop()
        if result == "TIMEOUT":
            error = "第 %d 步（%s）超时（%s）" % (
                index + 1,
                display.step_type_label(step_type),
                fail_detail,
            )
            return unwind_error(error, index)
        # OK / SKIP / TIMEOUT_CONTINUE 继续下一步
    return root_result("completed")
