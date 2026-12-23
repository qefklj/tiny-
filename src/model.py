# -*- coding: utf-8 -*-
"""动作流模型、校验、配置读写与运行日志。"""
import configparser
import copy
import datetime
import json
import math
import os
import re
import sys
import tempfile
import threading
from typing import Any, Dict, List, Optional, Tuple

import display
import winapi

FORMAT_NAME = "macro-flow"
FORMAT_VERSION = 1
STEP_TYPES = (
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
DEFAULT_SETTINGS = {"speed": 1.0, "loops": 1, "loop_interval_ms": 0}
WAIT_DEFAULTS = {
    "mode": "match",
    "tolerance": 12,
    "min_match_ratio": 0.9,
    "stable_hits": 2,
    "poll_ms": 100,
    "timeout_ms": 1800000,
    "on_timeout": "fail",
}
MAX_CONDITIONS = 20
ON_MATCH_VALUES = ("continue", "call_flow")
DEFAULT_HOTKEYS = {
    "record": "Ctrl+Alt+F9",
    "play": "Ctrl+Alt+F10",
    "wait_at_cursor": "Shift+Ctrl+Alt+C",
}
DEFAULT_CONDITION_SIZE = (40, 40)
UI_THEMES = ("light", "dark")
FONT_SCALES = ("1.0", "1.25", "1.5")
DEFAULT_THEME = "light"
DEFAULT_FONT_SCALE = 1.0
DEFAULT_COUNTDOWN_MS = 3000
DEFAULT_ESC_DOUBLE_MS = 2000
MAX_COUNTDOWN_MS = 10000
MIN_ESC_DOUBLE_MS = 500
MAX_ESC_DOUBLE_MS = 5000

_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
_INT_TEXT_RE = re.compile(r"^[+-]?\d+$")
_TRUE_TEXTS = ("1", "true", "yes", "on")
_CONDITION_SIZE_RE = re.compile(r"^\s*(\d+)\s*[xX*×]\s*(\d+)\s*$")
_STEP_MARKER_RE = re.compile(r"(?m)^([ \t]*)<\d+>[ \t]*")
_BUTTONS = ("left", "right", "middle")
_KEY_ACTIONS = ("press", "down", "up")
_WAIT_MODES = ("match", "not_match")
_ON_TIMEOUT_VALUES = ("fail", "continue")


class FlowError(ValueError):
    def __init__(self, errors: List[str]):
        self.errors = list(errors)
        super().__init__("；".join(self.errors))


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


# ---------- 动作流构建 ----------
def new_flow(name: str, screen: Tuple[int, int]) -> Dict[str, Any]:
    width, height = screen
    created = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
    return {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "meta": {
            "name": name,
            "created": created,
            "screen": {"width": int(width), "height": int(height)},
        },
        "settings": dict(DEFAULT_SETTINGS),
        "steps": [],
    }


def default_step(step_type: str) -> Dict[str, Any]:
    if step_type == "mouse_move":
        return {"type": "mouse_move", "x": 0, "y": 0}
    if step_type == "click":
        return {"type": "click", "x": 0, "y": 0, "button": "left", "count": 1}
    if step_type == "drag":
        return {
            "type": "drag",
            "x": 0,
            "y": 0,
            "to_x": 0,
            "to_y": 0,
            "button": "left",
            "duration_ms": 300,
        }
    if step_type == "scroll":
        return {"type": "scroll", "dy": 1}
    if step_type == "key":
        return {"type": "key", "keys": "enter", "action": "press"}
    if step_type == "text":
        return {"type": "text", "text": "文本"}
    if step_type == "sleep":
        return {"type": "sleep", "ms": 100}
    if step_type == "wait_region":
        return {
            "type": "wait_region",
            "region": {"x": 0, "y": 0, "w": 40, "h": 40},
            "mode": WAIT_DEFAULTS["mode"],
            "baseline": None,
            "tolerance": WAIT_DEFAULTS["tolerance"],
            "min_match_ratio": WAIT_DEFAULTS["min_match_ratio"],
            "stable_hits": WAIT_DEFAULTS["stable_hits"],
            "poll_ms": WAIT_DEFAULTS["poll_ms"],
            "timeout_ms": WAIT_DEFAULTS["timeout_ms"],
            "on_timeout": WAIT_DEFAULTS["on_timeout"],
        }
    if step_type == "wait_conditions":
        return {
            "type": "wait_conditions",
            "conditions": [],
            "poll_ms": WAIT_DEFAULTS["poll_ms"],
            "timeout_ms": WAIT_DEFAULTS["timeout_ms"],
            "on_timeout": WAIT_DEFAULTS["on_timeout"],
            "on_match": "continue",
            "target_flow": "",
        }
    if step_type == "stop_playback":
        return {"type": "stop_playback"}
    raise ValueError("未知的步骤类型：%s" % step_type)


def make_wait_region_step(
    region: Dict[str, Any],
    baseline: List[List[str]],
    mode: str = "match",
    comment: str = "",
) -> Dict[str, Any]:
    step = {
        "type": "wait_region",
        "region": copy.deepcopy(region),
        "mode": mode,
        "baseline": copy.deepcopy(baseline),
    }
    for key in ("tolerance", "min_match_ratio", "stable_hits", "poll_ms", "timeout_ms", "on_timeout"):
        step[key] = WAIT_DEFAULTS[key]
    if comment:
        step["comment"] = comment
    return step


def make_wait_condition(
    region: Dict[str, Any],
    baseline: List[List[str]],
    mode: str = "match",
) -> Dict[str, Any]:
    """构造单个等待条件（多条件等待的子项），补齐条件级默认值。"""
    condition = {
        "region": copy.deepcopy(region),
        "baseline": copy.deepcopy(baseline),
        "mode": mode,
    }
    for key in ("tolerance", "min_match_ratio", "stable_hits"):
        condition[key] = WAIT_DEFAULTS[key]
    return condition


def make_wait_conditions_step(
    conditions: List[Dict[str, Any]],
    on_match: str = "continue",
    target_flow: str = "",
    comment: str = "",
) -> Dict[str, Any]:
    """构造多条件等待步骤；conditions 深拷贝并逐项补齐默认值。"""
    items: List[Any] = []
    for raw in conditions or []:
        item = copy.deepcopy(raw)
        if isinstance(item, dict):
            for key in ("mode", "tolerance", "min_match_ratio", "stable_hits"):
                item.setdefault(key, WAIT_DEFAULTS[key])
        items.append(item)
    step: Dict[str, Any] = {
        "type": "wait_conditions",
        "conditions": items,
        "poll_ms": WAIT_DEFAULTS["poll_ms"],
        "timeout_ms": WAIT_DEFAULTS["timeout_ms"],
        "on_timeout": WAIT_DEFAULTS["on_timeout"],
        "on_match": on_match,
        "target_flow": "" if target_flow is None else str(target_flow),
    }
    if comment:
        step["comment"] = comment
    return step


# ---------- 校验 ----------
def validate_step(step: Any, index: int = 0) -> List[str]:
    step_no = "第 %d 步" % (index + 1)
    if not isinstance(step, dict):
        return [step_no + "：步骤必须是对象"]

    errors = []
    step_type = step.get("type")
    known_type = isinstance(step_type, str) and step_type in STEP_TYPES
    # 类型已知时在错误前缀里带上中文步骤名，便于定位到具体步骤
    if known_type:
        prefix = "%s（%s）：" % (step_no, display.step_type_label(step_type))
    else:
        prefix = step_no + "："

    def add(message: str) -> None:
        errors.append(prefix + message)

    def add_modifiers_error() -> None:
        if "modifiers" not in step:
            return
        modifiers = step["modifiers"]
        if not isinstance(modifiers, str):
            add("修饰键必须是文本")
            return
        try:
            winapi.parse_modifiers(modifiers)
        except ValueError as exc:
            add("修饰键不合法：%s" % exc)

    # 通用字段
    if "comment" in step and not isinstance(step["comment"], str):
        add("注释必须是文本")
    if "delay_ms" in step:
        delay = step["delay_ms"]
        if not _is_number(delay) or delay < 0:
            add("执行前等待必须是不小于 0 的数字")
    if "enabled" in step and not isinstance(step["enabled"], bool):
        add("步骤启用状态必须是布尔值")

    if not known_type:
        add("步骤类型必须是鼠标移动、点击、拖拽、滚轮、按键、输入文本、固定等待、等待区域、多条件等待、终止回放之一")
        return errors

    if step_type == "mouse_move":
        for field_name, label in (("x", "X 坐标"), ("y", "Y 坐标")):
            value = step.get(field_name, 0)
            if not _is_int(value):
                add("%s必须是整数" % label)

    elif step_type == "click":
        has_x = "x" in step
        has_y = "y" in step
        if has_x != has_y:
            add("X 坐标与 Y 坐标必须同时存在或同时省略")
        elif has_x:
            if not _is_int(step["x"]):
                add("X 坐标必须是整数")
            if not _is_int(step["y"]):
                add("Y 坐标必须是整数")
        button = step.get("button", "left")
        if button not in _BUTTONS:
            add("鼠标按键必须是左键、右键或中键之一")
        count = step.get("count", 1)
        if not _is_int(count) or count not in (1, 2):
            add("点击方式必须是单击或双击")
        add_modifiers_error()

    elif step_type == "drag":
        for field_name, label in (
            ("x", "起点 X 坐标"),
            ("y", "起点 Y 坐标"),
            ("to_x", "终点 X 坐标"),
            ("to_y", "终点 Y 坐标"),
        ):
            value = step.get(field_name, 0)
            if not _is_int(value):
                add("%s必须是整数" % label)
        button = step.get("button", "left")
        if button not in _BUTTONS:
            add("鼠标按键必须是左键、右键或中键之一")
        duration = step.get("duration_ms", 300)
        if not _is_number(duration) or duration < 0:
            add("拖拽时长必须是不小于 0 的数字")
        add_modifiers_error()

    elif step_type == "scroll":
        dy = step.get("dy", 1)
        if not _is_int(dy):
            add("滚动格数必须是整数")

    elif step_type == "key":
        keys = step.get("keys", "enter")
        if not isinstance(keys, str) or not keys.strip():
            add("按键组合必须是非空文本")
        else:
            try:
                winapi.parse_key_combo(keys)
            except ValueError as exc:
                add("按键组合不合法：%s" % exc)
        action = step.get("action", "press")
        if action not in _KEY_ACTIONS:
            add("按键方式必须是按下、按住或松开之一")

    elif step_type == "text":
        text = step.get("text", "文本")
        if not isinstance(text, str) or len(text) == 0:
            add("要输入的文字必须是非空文本")

    elif step_type == "sleep":
        ms = step.get("ms", 100)
        if not _is_number(ms) or ms < 0:
            add("等待时间必须是不小于 0 的数字")

    elif step_type == "wait_region":
        region = step.get("region")
        if not isinstance(region, dict):
            add("区域必须是对象（不能省略）")
        else:
            rx = region.get("x")
            if not _is_int(rx) or rx < 0:
                add("区域左上角 X 坐标必须是不小于 0 的整数")
            ry = region.get("y")
            if not _is_int(ry) or ry < 0:
                add("区域左上角 Y 坐标必须是不小于 0 的整数")
            rw = region.get("w")
            if not _is_int(rw) or rw < 5 or rw > 1000:
                add("区域宽度必须是 5 到 1000 之间的整数")
            rh = region.get("h")
            if not _is_int(rh) or rh < 5 or rh > 1000:
                add("区域高度必须是 5 到 1000 之间的整数")
        mode = step.get("mode", WAIT_DEFAULTS["mode"])
        if mode not in _WAIT_MODES:
            add("等待模式必须是“匹配基准”或“等待消失”")
        baseline = step.get("baseline")
        if not _is_valid_baseline(baseline):
            add("基准颜色必须是 5×5 的 #RRGGBB 颜色数组")
        tolerance = step.get("tolerance", WAIT_DEFAULTS["tolerance"])
        if not _is_int(tolerance) or tolerance < 0 or tolerance > 255:
            add("颜色容差必须是 0 到 255 之间的整数")
        min_ratio = step.get("min_match_ratio", WAIT_DEFAULTS["min_match_ratio"])
        if not _is_number(min_ratio) or min_ratio < 0 or min_ratio > 1:
            add("最低匹配比例必须是 0 到 1 之间的数字")
        stable_hits = step.get("stable_hits", WAIT_DEFAULTS["stable_hits"])
        if not _is_int(stable_hits) or stable_hits < 1:
            add("连续命中次数必须是不小于 1 的整数")
        poll_ms = step.get("poll_ms", WAIT_DEFAULTS["poll_ms"])
        if not _is_int(poll_ms) or poll_ms < 10:
            add("轮询间隔必须是不小于 10 的整数")
        timeout_ms = step.get("timeout_ms", WAIT_DEFAULTS["timeout_ms"])
        if not _is_number(timeout_ms) or timeout_ms < 1:
            add("超时时间必须是不小于 1 的数字")
        on_timeout = step.get("on_timeout", WAIT_DEFAULTS["on_timeout"])
        if on_timeout not in _ON_TIMEOUT_VALUES:
            add("超时处理必须是“超时后停止”或“超时后继续”")

    elif step_type == "wait_conditions":
        conditions = step.get("conditions")
        if not isinstance(conditions, list):
            add("条件列表必须是列表（不能省略）")
        else:
            if len(conditions) < 1:
                add("至少需要 1 个条件")
            elif len(conditions) > MAX_CONDITIONS:
                add("最多支持 %d 个条件" % MAX_CONDITIONS)
            for cond_index, condition in enumerate(conditions[:MAX_CONDITIONS]):
                cond_prefix = "条件 %d：" % (cond_index + 1)
                if not isinstance(condition, dict):
                    add(cond_prefix + "条件必须是对象")
                    continue
                region = condition.get("region")
                if not isinstance(region, dict):
                    add(cond_prefix + "区域必须是对象（不能省略）")
                else:
                    rx = region.get("x")
                    if not _is_int(rx) or rx < 0:
                        add(cond_prefix + "区域左上角 X 坐标必须是不小于 0 的整数")
                    ry = region.get("y")
                    if not _is_int(ry) or ry < 0:
                        add(cond_prefix + "区域左上角 Y 坐标必须是不小于 0 的整数")
                    rw = region.get("w")
                    if not _is_int(rw) or rw < 5 or rw > 1000:
                        add(cond_prefix + "区域宽度必须是 5 到 1000 之间的整数")
                    rh = region.get("h")
                    if not _is_int(rh) or rh < 5 or rh > 1000:
                        add(cond_prefix + "区域高度必须是 5 到 1000 之间的整数")
                cond_mode = condition.get("mode", WAIT_DEFAULTS["mode"])
                if cond_mode not in _WAIT_MODES:
                    add(cond_prefix + "等待模式必须是“匹配基准”或“等待消失”")
                cond_baseline = condition.get("baseline")
                if not _is_valid_baseline(cond_baseline):
                    add(cond_prefix + "基准颜色必须是 5×5 的 #RRGGBB 颜色数组")
                cond_tolerance = condition.get("tolerance", WAIT_DEFAULTS["tolerance"])
                if not _is_int(cond_tolerance) or cond_tolerance < 0 or cond_tolerance > 255:
                    add(cond_prefix + "颜色容差必须是 0 到 255 之间的整数")
                cond_ratio = condition.get("min_match_ratio", WAIT_DEFAULTS["min_match_ratio"])
                if not _is_number(cond_ratio) or cond_ratio < 0 or cond_ratio > 1:
                    add(cond_prefix + "最低匹配比例必须是 0 到 1 之间的数字")
                cond_stable = condition.get("stable_hits", WAIT_DEFAULTS["stable_hits"])
                if not _is_int(cond_stable) or cond_stable < 1:
                    add(cond_prefix + "连续命中次数必须是不小于 1 的整数")
        poll_ms = step.get("poll_ms", WAIT_DEFAULTS["poll_ms"])
        if not _is_int(poll_ms) or poll_ms < 10:
            add("轮询间隔必须是不小于 10 的整数")
        timeout_ms = step.get("timeout_ms", WAIT_DEFAULTS["timeout_ms"])
        if not _is_number(timeout_ms) or timeout_ms < 1:
            add("超时时间必须是不小于 1 的数字")
        on_timeout = step.get("on_timeout", WAIT_DEFAULTS["on_timeout"])
        if on_timeout not in _ON_TIMEOUT_VALUES:
            add("超时处理必须是“超时后停止”或“超时后继续”")
        on_match = step.get("on_match", "continue")
        if on_match not in ON_MATCH_VALUES:
            add("满足后处理必须是“继续本工作流”或“调用其他动作流”")
        if "target_flow" in step and not isinstance(step["target_flow"], str):
            add("调用动作流路径必须是文本")
        elif on_match == "call_flow":
            target_flow = step.get("target_flow", "")
            if not isinstance(target_flow, str) or not target_flow.strip():
                add("调用其他动作流时必须填写动作流路径")

    return errors


def _is_valid_baseline(baseline: Any) -> bool:
    if not isinstance(baseline, list) or len(baseline) != 5:
        return False
    for row in baseline:
        if not isinstance(row, list) or len(row) != 5:
            return False
        for item in row:
            if not isinstance(item, str) or not _COLOR_RE.match(item):
                return False
    return True


def validate_flow(data: Any) -> List[str]:
    if not isinstance(data, dict):
        return ["动作流顶层必须是对象"]

    errors = []

    if data.get("format") != FORMAT_NAME:
        errors.append('动作流格式标识必须是 "macro-flow"')

    version = data.get("version")
    if not _is_int(version) or version != FORMAT_VERSION:
        errors.append("动作流版本号不受支持：%s" % (version,))

    if "meta" in data:
        meta = data["meta"]
        if not isinstance(meta, dict):
            errors.append("基本信息必须是对象")
        else:
            if "name" in meta and not isinstance(meta["name"], str):
                errors.append("基本信息中的名称必须是文本")
            if "created" in meta and not isinstance(meta["created"], str):
                errors.append("基本信息中的创建时间必须是文本")
            if "screen" in meta:
                screen = meta["screen"]
                if not isinstance(screen, dict):
                    errors.append("基本信息中的屏幕信息必须是对象")
                else:
                    width = screen.get("width")
                    if not _is_int(width) or width <= 0:
                        errors.append("屏幕宽度必须是正整数")
                    height = screen.get("height")
                    if not _is_int(height) or height <= 0:
                        errors.append("屏幕高度必须是正整数")

    if "settings" in data:
        settings = data["settings"]
        if not isinstance(settings, dict):
            errors.append("流程设置必须是对象")
        else:
            if "speed" in settings:
                speed = settings["speed"]
                if not _is_number(speed) or speed < 0.1 or speed > 10:
                    errors.append("倍速必须是 0.1 到 10 之间的数字")
            if "loops" in settings:
                loops = settings["loops"]
                if not _is_int(loops) or loops < 0:
                    errors.append("循环次数必须是不小于 0 的整数")
            if "loop_interval_ms" in settings:
                interval = settings["loop_interval_ms"]
                if not _is_number(interval) or interval < 0:
                    errors.append("循环间隔必须是不小于 0 的数字")

    steps = data.get("steps")
    if not isinstance(steps, list):
        errors.append("步骤列表必须是列表")
    else:
        for index, step in enumerate(steps):
            errors.extend(validate_step(step, index))

    return errors


# ---------- 读写 ----------
def load_flow(path: str) -> Dict[str, Any]:
    with open(path, "r", encoding="utf-8-sig") as handle:
        text = handle.read()
    # 兼容两种写法：标准 JSON，以及 save_flow 输出的步骤行前带 <N> 序号标记的文本
    try:
        data = json.loads(_STEP_MARKER_RE.sub(r"\1", text))
    except ValueError as exc:
        raise FlowError(["不是合法的 JSON：%s" % exc])
    errors = validate_flow(data)
    if errors:
        raise FlowError(errors)
    return data


def _ordered_step(step: Any) -> Any:
    """步骤序列化时把注释 comment 放在最前面，方便直接改 JSON 时先看到关键说明。"""
    if not isinstance(step, dict):
        return step
    ordered: Dict[str, Any] = {}
    if "comment" in step:
        ordered["comment"] = step["comment"]
    for key, value in step.items():
        if key != "comment":
            ordered[key] = value
    return ordered


def format_flow_text(flow: Dict[str, Any]) -> str:
    """生成便于直接编辑的动作流文本。

    - 顶层字段保持缩进 2 的 JSON 排版；
    - steps 中每个步骤占一行，行首带 <1>、<2>… 序号标记（加载时忽略），便于搜索定位；
    - 每个步骤内 comment 排在最前面，其余字段保持原有顺序。
    """
    blocks: List[str] = []
    for key, value in flow.items():
        key_text = json.dumps(key, ensure_ascii=False)
        if key == "steps" and isinstance(value, list):
            if not value:
                blocks.append("  %s: []" % key_text)
                continue
            step_lines: List[str] = []
            last = len(value) - 1
            for index, step in enumerate(value):
                step_text = json.dumps(_ordered_step(step), ensure_ascii=False)
                comma = "," if index < last else ""
                step_lines.append("    <%d> %s%s" % (index + 1, step_text, comma))
            blocks.append(
                "  %s: [\n%s\n  ]" % (key_text, "\n".join(step_lines))
            )
        else:
            rendered = json.dumps(value, ensure_ascii=False, indent=2)
            rendered = rendered.replace("\n", "\n  ")
            blocks.append("  %s: %s" % (key_text, rendered))
    return "{\n" + ",\n".join(blocks) + "\n}\n"


def save_flow(path: str, flow: Dict[str, Any]) -> None:
    errors = validate_flow(flow)
    if errors:
        raise FlowError(errors)
    text = format_flow_text(flow)
    _atomic_write_text(path, text)


def _atomic_write_text(path: str, text: str) -> None:
    target = os.path.abspath(path)
    directory = os.path.dirname(target) or "."
    if not os.path.isdir(directory):
        os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(prefix=".macro_tmp_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, target)
    except Exception:
        try:
            if os.path.exists(temp_path):
                os.remove(temp_path)
        except OSError:
            pass
        raise


# ---------- 流程参数读取 ----------
def get_settings(flow: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(DEFAULT_SETTINGS)
    settings = flow.get("settings")
    if isinstance(settings, dict):
        merged.update(settings)
    return merged


def wait_params(step: Dict[str, Any]) -> Dict[str, Any]:
    params = {}
    for key in ("mode", "tolerance", "min_match_ratio", "stable_hits", "poll_ms", "timeout_ms", "on_timeout"):
        params[key] = step.get(key, WAIT_DEFAULTS[key])
    return params


def condition_params(condition: Dict[str, Any]) -> Dict[str, Any]:
    """单个等待条件的参数（模式/容差/比例/连续命中）与默认值合并。"""
    params = {}
    for key in ("mode", "tolerance", "min_match_ratio", "stable_hits"):
        params[key] = condition.get(key, WAIT_DEFAULTS[key])
    return params


def multi_wait_params(step: Dict[str, Any]) -> Dict[str, Any]:
    """多条件等待的全局参数与默认值合并。"""
    defaults = {
        "poll_ms": WAIT_DEFAULTS["poll_ms"],
        "timeout_ms": WAIT_DEFAULTS["timeout_ms"],
        "on_timeout": WAIT_DEFAULTS["on_timeout"],
        "on_match": "continue",
        "target_flow": "",
    }
    params = {}
    for key, default in defaults.items():
        value = step.get(key, default)
        if key == "target_flow" and not isinstance(value, str):
            value = ""
        params[key] = value
    return params


def get_delay_ms(step: Dict[str, Any]) -> float:
    return float(step.get("delay_ms", 0))


def is_enabled(step: Dict[str, Any]) -> bool:
    return bool(step.get("enabled", True))


# ---------- 路径、配置与日志 ----------
def app_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    main_module = sys.modules.get("__main__")
    main_file = getattr(main_module, "__file__", None) if main_module is not None else None
    if main_file:
        return os.path.dirname(os.path.abspath(main_file))
    return os.getcwd()


def _directory_is_writable(directory: str) -> bool:
    try:
        fd, probe_path = tempfile.mkstemp(prefix=".macro_probe_", dir=directory)
    except OSError:
        return False
    try:
        os.close(fd)
    except OSError:
        pass
    try:
        os.remove(probe_path)
    except OSError:
        return False
    return True


def config_dir() -> str:
    candidate = app_dir()
    if _directory_is_writable(candidate):
        return candidate
    appdata = os.environ.get("APPDATA")
    if appdata:
        fallback = os.path.join(appdata, "macro")
    else:
        fallback = os.path.join(os.path.expanduser("~"), ".macro")
    os.makedirs(fallback, exist_ok=True)
    return fallback


def ini_path() -> str:
    return os.path.join(config_dir(), "macro.ini")


def log_path() -> str:
    return os.path.join(config_dir(), "macro.log")


def _default_config() -> Dict[str, Dict[str, str]]:
    return {
        "hotkeys": {
            "record": DEFAULT_HOTKEYS["record"],
            "play": DEFAULT_HOTKEYS["play"],
            "wait_at_cursor": DEFAULT_HOTKEYS["wait_at_cursor"],
        },
        "record": {"mouse_path": "0", "condition_size": "40x40"},
        "ui": {
            "last_file": "",
            "theme": DEFAULT_THEME,
            "font_scale": "1.0",
            "always_on_top": "0",
            "window_geometry": "",
        },
        "playback": {"countdown_ms": str(DEFAULT_COUNTDOWN_MS)},
        "safety": {"esc_stop": "1", "esc_double_ms": str(DEFAULT_ESC_DOUBLE_MS)},
    }


def _ini_line(key: str, value: Any) -> str:
    text = "" if value is None else str(value)
    if text == "":
        return "%s =" % key
    return "%s = %s" % (key, text)


def _format_config_text(config: Dict[str, Any]) -> str:
    # 写出顺序与 _default_config() 的声明顺序一致，段间空行，末尾换行
    lines: List[str] = []
    for section, section_defaults in _default_config().items():
        if lines:
            lines.append("")
        lines.append("[%s]" % section)
        given = config.get(section) if isinstance(config.get(section), dict) else {}
        for key, default_value in section_defaults.items():
            value = given.get(key, default_value)
            if value is None:
                value = default_value
            lines.append(_ini_line(key, value))
    return "\n".join(lines) + "\n"


def load_config(path: Optional[str] = None) -> Dict[str, Dict[str, str]]:
    target = path if path else ini_path()
    defaults = _default_config()
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(target, encoding="utf-8-sig")
    except (configparser.Error, OSError, UnicodeError):
        # 配置文件损坏时退回默认值，避免程序无法启动
        pass
    result = {}
    for section, section_defaults in defaults.items():
        values = {}
        for option, default_value in section_defaults.items():
            try:
                value = parser.get(section, option)
            except (configparser.Error, KeyError):
                value = default_value
            values[option] = str(value).strip()
        result[section] = values
    return result


def save_config(config: Dict[str, Any], path: Optional[str] = None) -> None:
    target = path if path else ini_path()
    normalized = {}
    defaults = _default_config()
    for section, section_defaults in defaults.items():
        given = config.get(section) if isinstance(config, dict) else None
        given = given if isinstance(given, dict) else {}
        section_values = {}
        for key, default_value in section_defaults.items():
            value = given.get(key, default_value)
            if value is None:
                value = default_value
            section_values[key] = str(value)
        normalized[section] = section_values
    _atomic_write_text(target, _format_config_text(normalized))


def ensure_config() -> Dict[str, Dict[str, str]]:
    path = ini_path()
    if not os.path.exists(path):
        _atomic_write_text(path, _format_config_text(_default_config()))
    return load_config()


def parse_condition_size(text: str) -> Tuple[int, int]:
    if not isinstance(text, str):
        return DEFAULT_CONDITION_SIZE
    match = _CONDITION_SIZE_RE.match(text)
    if not match:
        return DEFAULT_CONDITION_SIZE
    width = max(10, min(400, int(match.group(1))))
    height = max(10, min(400, int(match.group(2))))
    return width, height


def hotkeys_from_config(config: Dict[str, Any]) -> Dict[str, str]:
    hotkeys = {}
    if isinstance(config, dict):
        section = config.get("hotkeys")
        if isinstance(section, dict):
            hotkeys = section
    result = {}
    for key in ("record", "play", "wait_at_cursor"):
        value = hotkeys.get(key)
        if not isinstance(value, str) or not value:
            value = DEFAULT_HOTKEYS[key]
        result[key] = value
    return result


# ---------- 配置归一化（非法值一律回默认，绝不抛异常） ----------
def _config_text(config: Any, section: str, key: str, default: str) -> str:
    if not isinstance(config, dict):
        return default
    section_values = config.get(section)
    if not isinstance(section_values, dict):
        return default
    value = section_values.get(key)
    if value is None:
        return default
    return str(value).strip()


def _config_bool(text: str) -> bool:
    return text.lower() in _TRUE_TEXTS


def _config_int(text: str, minimum: int, maximum: int, default: int) -> int:
    if not _INT_TEXT_RE.match(text):
        return default
    value = int(text)
    if value < minimum or value > maximum:
        return default
    return value


def ui_theme(config: Any) -> str:
    """界面主题名；只接受 light / dark。"""
    text = _config_text(config, "ui", "theme", DEFAULT_THEME).lower()
    return text if text in UI_THEMES else DEFAULT_THEME


def ui_font_scale(config: Any) -> float:
    """字号缩放；只接受 1.0 / 1.25 / 1.5（可写成 1、125%、150%）。"""
    text = _config_text(config, "ui", "font_scale", "1.0").lower()
    percent = text.endswith("%")
    if percent:
        text = text[:-1].strip()
    try:
        value = float(text)
    except ValueError:
        return DEFAULT_FONT_SCALE
    if percent:
        value /= 100.0
    if not math.isfinite(value):
        return DEFAULT_FONT_SCALE
    for allowed in FONT_SCALES:
        if abs(value - float(allowed)) < 1e-9:
            return float(allowed)
    return DEFAULT_FONT_SCALE


def ui_always_on_top(config: Any) -> bool:
    """窗口置顶开关。"""
    return _config_bool(_config_text(config, "ui", "always_on_top", "0"))


def ui_window_geometry(config: Any) -> str:
    """记忆的主窗口几何串；空串表示未记忆。"""
    return _config_text(config, "ui", "window_geometry", "")


def playback_countdown_ms(config: Any) -> int:
    """回放前倒计时毫秒数；0 表示关闭。"""
    return _config_int(
        _config_text(config, "playback", "countdown_ms", str(DEFAULT_COUNTDOWN_MS)),
        0,
        MAX_COUNTDOWN_MS,
        DEFAULT_COUNTDOWN_MS,
    )


def safety_settings(config: Any) -> Dict[str, Any]:
    """Esc 保底退出设置：{"enabled": bool, "double_ms": int}。"""
    enabled = _config_bool(_config_text(config, "safety", "esc_stop", "1"))
    double_ms = _config_int(
        _config_text(config, "safety", "esc_double_ms", str(DEFAULT_ESC_DOUBLE_MS)),
        MIN_ESC_DOUBLE_MS,
        MAX_ESC_DOUBLE_MS,
        DEFAULT_ESC_DOUBLE_MS,
    )
    return {"enabled": enabled, "double_ms": double_ms}


class RunLogger:
    MAX_BYTES = 1024 * 1024

    def __init__(self, path: str):
        self.path = path
        parent = os.path.dirname(os.path.abspath(path))
        if parent:
            os.makedirs(parent, exist_ok=True)
        self._lock = threading.Lock()
        self._closed = False
        self._rotate_if_needed()
        self._file = open(path, "a", encoding="utf-8", newline="\n")

    def _rotate_if_needed(self) -> None:
        try:
            size = os.path.getsize(self.path)
        except OSError:
            return
        if size < self.MAX_BYTES:
            return
        backup = self.path + ".1"
        try:
            if os.path.exists(backup):
                os.remove(backup)
            os.replace(self.path, backup)
        except OSError:
            pass

    @staticmethod
    def _timestamp() -> str:
        now = datetime.datetime.now()
        return now.strftime("%Y-%m-%d %H:%M:%S") + ".%03d" % (now.microsecond // 1000)

    def _write_line(self, line: str) -> None:
        with self._lock:
            if self._closed or self._file is None:
                return
            self._file.write(line + "\n")
            self._file.flush()

    def info(self, message: str) -> None:
        self._write_line("%s 信息 %s" % (self._timestamp(), message))

    def step(
        self,
        index: int,
        step_type: str,
        elapsed_ms: float,
        result: str,
        extra: str = "",
    ) -> None:
        line = "%s 步骤 %s %s 耗时=%.1f 毫秒 结果=%s" % (
            self._timestamp(),
            index,
            display.step_type_label(step_type),
            float(elapsed_ms),
            display.result_label(result),
        )
        if extra:
            line += " 说明=%s" % extra
        self._write_line(line)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            if self._file is not None:
                try:
                    self._file.flush()
                except Exception:
                    pass
                try:
                    self._file.close()
                except Exception:
                    pass
                self._file = None
