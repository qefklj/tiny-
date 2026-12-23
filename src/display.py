# -*- coding: utf-8 -*-
"""显示层中文化：枚举值/按键/步骤摘要的中文映射与反向转换。

纯逻辑模块，不依赖 winapi/model/tkinter；JSON 与 ini 中仍使用英文规范值，
只在界面、日志与错误信息里通过本模块转换。
"""
from typing import Any, Dict, Optional

STEP_TYPE_LABELS = {
    "mouse_move": "鼠标移动",
    "click": "点击",
    "drag": "拖拽",
    "scroll": "滚轮",
    "key": "按键",
    "text": "输入文本",
    "sleep": "固定等待",
    "wait_region": "等待区域",
    "wait_conditions": "多条件等待",
    "stop_playback": "终止回放",
}
STEP_TYPES_ORDER = (
    "mouse_move",
    "click",
    "drag",
    "scroll",
    "key",
    "text",
    "sleep",
    "wait_region",
    "wait_conditions",
    "stop_playback",
)
BUTTON_LABELS = {"left": "左键", "right": "右键", "middle": "中键"}
ACTION_LABELS = {"press": "按下", "down": "按住", "up": "松开"}
MODE_LABELS = {"match": "匹配基准", "not_match": "等待消失"}
ON_TIMEOUT_LABELS = {"fail": "超时后停止", "continue": "超时后继续"}
ON_MATCH_LABELS = {"continue": "继续本工作流", "call_flow": "调用其他动作流"}
CLICK_COUNT_LABELS = {1: "单击", 2: "双击"}
RESULT_LABELS = {
    "OK": "成功",
    "SKIP": "跳过",
    "ABORTED": "已中止",
    "TIMEOUT": "超时",
    "TIMEOUT_CONTINUE": "超时后继续",
    "ERROR": "失败",
    "STOPPED": "已终止",
}

# 与 winapi 的修饰键规范顺序保持一致：ctrl、alt、shift、win
_MODIFIER_ORDER = ("ctrl", "alt", "shift", "win")
_MODIFIER_LABELS = {"ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}
_KEY_NAME_LABELS = {
    "enter": "回车",
    "tab": "制表",
    "esc": "Esc",
    "space": "空格",
    "backspace": "退格",
    "delete": "删除",
    "insert": "插入",
    "home": "行首",
    "end": "行尾",
    "pageup": "上翻页",
    "pagedown": "下翻页",
    "up": "上方向键",
    "down": "下方向键",
    "left": "左方向键",
    "right": "右方向键",
}

_LONG_DELAY_MS = 1000
_TEXT_SUMMARY_LIMIT = 15


def _label(value: Any, labels: Dict[Any, str]) -> Any:
    try:
        return labels.get(value, value)
    except TypeError:
        return value


def _value_from_label(text: Any, labels: Dict[Any, str]) -> Optional[Any]:
    if not isinstance(text, str):
        return None
    raw = text.strip()
    if raw in labels:
        return raw
    for value, label in labels.items():
        if raw == label:
            return value
    return None


def step_type_label(value: Any) -> str:
    return _label(value, STEP_TYPE_LABELS)


def step_type_from_label(text: Any) -> Optional[str]:
    value = _value_from_label(text, STEP_TYPE_LABELS)
    if value is None:
        return None
    return str(value)


def button_label(value: Any) -> Any:
    return _label(value, BUTTON_LABELS)


def button_from_label(text: Any) -> Optional[str]:
    value = _value_from_label(text, BUTTON_LABELS)
    if value is None:
        return None
    return str(value)


def action_label(value: Any) -> Any:
    return _label(value, ACTION_LABELS)


def action_from_label(text: Any) -> Optional[str]:
    value = _value_from_label(text, ACTION_LABELS)
    if value is None:
        return None
    return str(value)


def mode_label(value: Any) -> Any:
    return _label(value, MODE_LABELS)


def mode_from_label(text: Any) -> Optional[str]:
    value = _value_from_label(text, MODE_LABELS)
    if value is None:
        return None
    return str(value)


def on_timeout_label(value: Any) -> Any:
    return _label(value, ON_TIMEOUT_LABELS)


def on_timeout_from_label(text: Any) -> Optional[str]:
    value = _value_from_label(text, ON_TIMEOUT_LABELS)
    if value is None:
        return None
    return str(value)


def on_match_label(value: Any) -> Any:
    return _label(value, ON_MATCH_LABELS)


def on_match_from_label(text: Any) -> Optional[str]:
    value = _value_from_label(text, ON_MATCH_LABELS)
    if value is None:
        return None
    return str(value)


def click_count_label(count: Any) -> str:
    if isinstance(count, bool):
        return str(count)
    try:
        number = int(count)
    except (TypeError, ValueError):
        return str(count)
    if number in CLICK_COUNT_LABELS:
        return CLICK_COUNT_LABELS[number]
    return str(count)


def click_count_from_label(text: Any) -> Optional[int]:
    if isinstance(text, bool) or text is None:
        return None
    if isinstance(text, int):
        return text if text in CLICK_COUNT_LABELS else None
    raw = str(text).strip()
    for value, label in CLICK_COUNT_LABELS.items():
        if raw == label:
            return value
    try:
        number = int(raw)
    except ValueError:
        return None
    if number in CLICK_COUNT_LABELS:
        return number
    return None


def result_label(code: Any) -> Any:
    return _label(code, RESULT_LABELS)


def _display_key_token(token: str, lower: str) -> str:
    if lower in _KEY_NAME_LABELS:
        return _KEY_NAME_LABELS[lower]
    if lower.startswith("f") and lower[1:].isdigit():
        number = int(lower[1:])
        if 1 <= number <= 24:
            return "F%d" % number
    if len(token) == 1 and token.isalpha():
        return token.upper()
    # 数字、符号与未知片段保留原文
    return token


def key_combo_display(keys_spec: str) -> str:
    if not isinstance(keys_spec, str):
        return str(keys_spec)
    if not keys_spec.strip():
        return keys_spec
    raw_tokens = [part.strip() for part in keys_spec.split("+")]
    if any(not token for token in raw_tokens):
        return keys_spec
    modifiers = set()
    others = []
    for token in raw_tokens:
        lower = token.lower()
        if lower in _MODIFIER_LABELS:
            modifiers.add(lower)
        else:
            others.append(_display_key_token(token, lower))
    ordered_modifiers = [
        _MODIFIER_LABELS[name] for name in _MODIFIER_ORDER if name in modifiers
    ]
    return "+".join(ordered_modifiers + others)


def format_number(value: Any) -> str:
    if isinstance(value, bool):
        return str(value)
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return ("%.6f" % value).rstrip("0").rstrip(".")
    return str(value)


_MODIFIER_ALIASES = {"control": "ctrl", "windows": "win"}


def modifiers_display(spec: Any) -> str:
    """修饰键规范串（如 "ctrl+shift"）转显示串（"Ctrl+Shift"）；空或非法返回空串。"""
    if not isinstance(spec, str):
        return ""
    raw = spec.strip()
    if not raw:
        return ""
    tokens = []
    for part in raw.split("+"):
        lower = part.strip().lower()
        if not lower:
            continue
        lower = _MODIFIER_ALIASES.get(lower, lower)
        tokens.append(_MODIFIER_LABELS.get(lower, part.strip()))
    return "+".join(tokens)


def format_clock(seconds: Any) -> str:
    """耗时秒数转 MM:SS（超过 1 小时为 H:MM:SS），负数与非法值按 0 处理。"""
    try:
        total = int(float(seconds))
    except (TypeError, ValueError):
        total = 0
    if total < 0:
        total = 0
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, secs)
    return "%02d:%02d" % (minutes, secs)


def _format_scroll(dy: Any) -> str:
    if isinstance(dy, (int, float)) and not isinstance(dy, bool):
        if dy > 0:
            return "滚轮 向上 %s 格" % format_number(dy)
        if dy < 0:
            return "滚轮 向下 %s 格" % format_number(-dy)
        return "滚轮 0 格"
    return "滚轮 %s 格" % format_number(dy)


def _format_step_summary(step: Dict[str, Any]) -> str:
    step_type = step.get("type", "")
    if step_type == "mouse_move":
        return "鼠标移动 (%s, %s)" % (
            format_number(step.get("x", 0)),
            format_number(step.get("y", 0)),
        )
    if step_type == "click":
        button = button_label(step.get("button", "left"))
        count = click_count_label(step.get("count", 1))
        head = "%s%s" % (button, count)
        prefix = modifiers_display(step.get("modifiers"))
        if prefix:
            head = "%s+%s" % (prefix, head)
        if "x" in step and "y" in step:
            return "%s (%s, %s)" % (
                head,
                format_number(step.get("x", 0)),
                format_number(step.get("y", 0)),
            )
        return "%s（当前位置）" % head
    if step_type == "drag":
        summary = "拖拽 %s (%s, %s) → (%s, %s)" % (
            button_label(step.get("button", "left")),
            format_number(step.get("x", 0)),
            format_number(step.get("y", 0)),
            format_number(step.get("to_x", 0)),
            format_number(step.get("to_y", 0)),
        )
        prefix = modifiers_display(step.get("modifiers"))
        if prefix:
            summary = "%s+%s" % (prefix, summary)
        return summary
    if step_type == "scroll":
        return _format_scroll(step.get("dy", 1))
    if step_type == "key":
        summary = "按键 %s" % key_combo_display(step.get("keys", "enter"))
        action = step.get("action", "press")
        if action != "press":
            summary += "（%s）" % action_label(action)
        return summary
    if step_type == "text":
        text = str(step.get("text", ""))
        if len(text) > _TEXT_SUMMARY_LIMIT:
            text = text[:_TEXT_SUMMARY_LIMIT] + "…"
        return "输入文本「%s」" % text
    if step_type == "sleep":
        return "固定等待 %s 毫秒" % format_number(step.get("ms", 100))
    if step_type == "wait_region":
        region = step.get("region") if isinstance(step.get("region"), dict) else {}
        return "等待区域 %s (%s, %s, %s×%s) 容差 %s 最低比例 %s" % (
            mode_label(step.get("mode", "match")),
            format_number(region.get("x", 0)),
            format_number(region.get("y", 0)),
            format_number(region.get("w", 0)),
            format_number(region.get("h", 0)),
            format_number(step.get("tolerance", 12)),
            format_number(step.get("min_match_ratio", 0.9)),
        )
    if step_type == "wait_conditions":
        conditions = step.get("conditions")
        if not isinstance(conditions, list):
            conditions = []
        parts = []
        for condition in conditions:
            if not isinstance(condition, dict):
                continue
            region = condition.get("region") if isinstance(condition.get("region"), dict) else {}
            parts.append(
                "%s (%s, %s, %s×%s)"
                % (
                    mode_label(condition.get("mode", "match")),
                    format_number(region.get("x", 0)),
                    format_number(region.get("y", 0)),
                    format_number(region.get("w", 0)),
                    format_number(region.get("h", 0)),
                )
            )
        on_match = step.get("on_match", "continue")
        if on_match == "call_flow":
            target = step.get("target_flow")
            target_text = target.strip() if isinstance(target, str) else ""
            tail = "调用动作流 %s" % (target_text if target_text else "（未设置）")
        else:
            tail = "继续本工作流"
        return "多条件等待 %d 项 [%s] → %s" % (len(parts), "、".join(parts), tail)
    if step_type == "stop_playback":
        return "终止回放"
    return "未知步骤（%s）" % step_type


def format_step_cells(index0: int, step: Dict[str, Any]) -> Dict[str, Any]:
    """步骤的分列数据：序号、启用状态、中文步骤名、摘要（含备注与长等待提示）、延时。"""
    enabled = bool(step.get("enabled", True))
    summary = _format_step_summary(step)
    comment = step.get("comment")
    if comment:
        summary += "  备注：%s" % comment
    try:
        delay_ms = float(step.get("delay_ms", 0) or 0)
    except (TypeError, ValueError):
        delay_ms = 0.0
    if delay_ms > _LONG_DELAY_MS:
        # 用原始值格式化，保持与 v0.2 列表行逐字节一致
        summary += "  [长等待 %s 毫秒]" % format_number(step.get("delay_ms"))
    return {
        "index": "%03d" % (index0 + 1),
        "enabled": enabled,
        "type": step_type_label(step.get("type", "")),
        "summary": summary,
        "delay_ms": delay_ms,
    }


def format_step_line(index0: int, step: Dict[str, Any]) -> str:
    """编辑窗口列表行：序号、启用状态、中文步骤摘要、备注与长等待提示。"""
    cells = format_step_cells(index0, step)
    prefix = "%s [%s] " % (cells["index"], "启用" if cells["enabled"] else "禁用")
    return prefix + cells["summary"]
