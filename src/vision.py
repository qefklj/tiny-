# -*- coding: utf-8 -*-
"""5×5 网格取色比较与等待区域轮询。"""
import re
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional, Tuple

import model
import winapi

GRID_COLS = 5
GRID_ROWS = 5
TOTAL_POINTS = GRID_COLS * GRID_ROWS

_INVALID_PIXEL = 0xFFFFFFFF
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


class VisionError(RuntimeError):
    """取色/采样相关的错误。"""


@dataclass
class RegionEvaluation:
    hit_count: int
    total: int
    ratio: float
    hits: List[bool]
    matches_baseline: bool
    invalid_count: int
    all_invalid: bool


@dataclass
class WaitOutcome:
    status: str
    elapsed_ms: float
    attempts: int
    last_eval: Optional[RegionEvaluation]


@dataclass
class MultiWaitOutcome:
    status: str
    elapsed_ms: float
    attempts: int
    last_evals: List[Optional[RegionEvaluation]]


def grid_points(region: Dict[str, int]) -> List[Tuple[int, int]]:
    """按行优先返回区域内 5×5 网格各格中心点（桌面绝对坐标）。"""
    x = int(region["x"])
    y = int(region["y"])
    width = int(region["w"])
    height = int(region["h"])
    points = []
    for row in range(GRID_ROWS):
        for col in range(GRID_COLS):
            points.append((
                x + int((col + 0.5) * width / GRID_COLS),
                y + int((row + 0.5) * height / GRID_ROWS),
            ))
    return points


def pixel_to_rgb(pixel: int) -> Optional[Tuple[int, int, int]]:
    """COLORREF（0x00BBGGRR）转 (r, g, b)；0xFFFFFFFF 表示取色失败。"""
    value = int(pixel) & 0xFFFFFFFF
    if value == _INVALID_PIXEL:
        return None
    return (value & 0xFF, (value >> 8) & 0xFF, (value >> 16) & 0xFF)


def pixel_to_hex(pixel: int) -> Optional[str]:
    rgb = pixel_to_rgb(pixel)
    if rgb is None:
        return None
    return "#%02X%02X%02X" % rgb


def hex_to_rgb(text: str) -> Tuple[int, int, int]:
    """解析 #RRGGBB（大小写均可）；非法时抛 ValueError。"""
    if not isinstance(text, str):
        raise ValueError("无效的颜色值: %r" % (text,))
    normalized = text.strip()
    if not _HEX_RE.match(normalized):
        raise ValueError("无效的颜色值: %r" % (text,))
    return (
        int(normalized[1:3], 16),
        int(normalized[3:5], 16),
        int(normalized[5:7], 16),
    )


def sample_baseline(region: Dict[str, int]) -> List[List[str]]:
    """采样 5×5 基准颜色；区域过小或任一点取色失败时抛 VisionError。"""
    width = int(region["w"])
    height = int(region["h"])
    if width < GRID_COLS or height < GRID_ROWS:
        raise VisionError("区域太小，无法采样 5×5 网格：w=%d h=%d" % (width, height))
    points = grid_points(region)
    pixels = winapi.get_pixels(points)
    if len(pixels) < TOTAL_POINTS:
        raise VisionError("取色返回点数不足：%d/%d" % (len(pixels), TOTAL_POINTS))
    rows = []
    for row in range(GRID_ROWS):
        colors = []
        for col in range(GRID_COLS):
            index = row * GRID_COLS + col
            hex_color = pixel_to_hex(pixels[index])
            if hex_color is None:
                px, py = points[index]
                raise VisionError("采样失败：坐标 (%d, %d) 取色无效" % (px, py))
            colors.append(hex_color)
        rows.append(colors)
    return rows


def evaluate_region(
    region: Dict[str, int],
    baseline: List[List[str]],
    tolerance: float,
    min_match_ratio: float,
) -> RegionEvaluation:
    """对区域当前颜色与基准逐点比较，返回评估结果。"""
    points = grid_points(region)
    pixels = winapi.get_pixels(points)
    hits = []
    hit_count = 0
    invalid_count = 0
    for row in range(GRID_ROWS):
        for col in range(GRID_COLS):
            index = row * GRID_COLS + col
            pixel = pixels[index] if index < len(pixels) else _INVALID_PIXEL
            actual = pixel_to_rgb(pixel)
            if actual is None:
                # 取色失败按未命中处理，同时单独计数供全失败判断
                invalid_count += 1
                hits.append(False)
                continue
            base_r, base_g, base_b = hex_to_rgb(baseline[row][col])
            act_r, act_g, act_b = actual
            max_diff = max(
                abs(act_r - base_r),
                abs(act_g - base_g),
                abs(act_b - base_b),
            )
            matched = max_diff <= tolerance
            hits.append(matched)
            if matched:
                hit_count += 1
    ratio = hit_count / float(TOTAL_POINTS)
    return RegionEvaluation(
        hit_count=hit_count,
        total=TOTAL_POINTS,
        ratio=ratio,
        hits=hits,
        matches_baseline=ratio >= min_match_ratio,
        invalid_count=invalid_count,
        all_invalid=invalid_count == TOTAL_POINTS,
    )


def condition_satisfied(evaluation: RegionEvaluation, mode: str) -> bool:
    """判断一次评估在给定模式下是否满足放行条件。"""
    if mode == "match":
        return bool(evaluation.matches_baseline)
    if mode == "not_match":
        # 全部取色失败时无法判断"不再匹配"，避免锁屏/断开时误放行
        return (not evaluation.matches_baseline) and (not evaluation.all_invalid)
    raise ValueError("无效的等待模式: %s" % (mode,))


def wait_for_region(
    step: Dict,
    stop_event,
    on_poll: Optional[Callable[[RegionEvaluation, float, int], None]] = None,
) -> WaitOutcome:
    """轮询区域直到连续满足 stable_hits 次、超时或被中止。"""
    params = model.wait_params(step)
    region = step["region"]
    baseline = step["baseline"]
    mode = params["mode"]
    tolerance = params["tolerance"]
    min_match_ratio = params["min_match_ratio"]
    stable_hits = int(params["stable_hits"])
    poll_ms = float(params["poll_ms"])
    timeout_ms = float(params["timeout_ms"])

    start = time.monotonic()
    deadline = start + timeout_ms / 1000.0
    attempts = 0
    streak = 0
    last_eval = None
    while True:
        if stop_event.is_set():
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return WaitOutcome("aborted", elapsed_ms, attempts, last_eval)
        attempts += 1
        evaluation = evaluate_region(region, baseline, tolerance, min_match_ratio)
        elapsed_ms = (time.monotonic() - start) * 1000.0
        last_eval = evaluation
        if on_poll is not None:
            on_poll(evaluation, elapsed_ms, attempts)
        if condition_satisfied(evaluation, mode):
            streak += 1
        else:
            streak = 0
        if streak >= stable_hits:
            return WaitOutcome("matched", elapsed_ms, attempts, evaluation)
        if elapsed_ms >= timeout_ms:
            return WaitOutcome("timeout", elapsed_ms, attempts, evaluation)
        # 固定节拍轮询：下一次采样时刻以 start 为基准，采样耗时自然从间隔中扣除；
        # 同时受超时截止时刻约束，避免 timeout_ms 小于 poll_ms 时睡过头。
        next_at = start + attempts * poll_ms / 1000.0
        now = time.monotonic()
        remaining = min(next_at - now, deadline - now)
        if remaining > 0:
            # 用 Event.wait 等待，stop_event 置位时可立即唤醒
            stop_event.wait(remaining)


def wait_for_conditions(
    step: Dict,
    stop_event,
    on_poll: Optional[Callable[[List[RegionEvaluation], float, int], None]] = None,
) -> MultiWaitOutcome:
    """轮询多条件：所有条件各自连续满足 stable_hits 次才放行，超时或被中止。"""
    conditions = step.get("conditions")
    if not isinstance(conditions, list) or not conditions:
        raise ValueError("多条件等待至少需要 1 个条件")
    params = model.multi_wait_params(step)
    poll_ms = float(params["poll_ms"])
    timeout_ms = float(params["timeout_ms"])
    cond_params = [model.condition_params(cond) for cond in conditions]
    modes = [p["mode"] for p in cond_params]
    stable_hits = [int(p["stable_hits"]) for p in cond_params]

    start = time.monotonic()
    deadline = start + timeout_ms / 1000.0
    attempts = 0
    streaks = [0] * len(conditions)
    last_evals: List[Optional[RegionEvaluation]] = [None] * len(conditions)
    while True:
        if stop_event.is_set():
            elapsed_ms = (time.monotonic() - start) * 1000.0
            return MultiWaitOutcome("aborted", elapsed_ms, attempts, last_evals)
        attempts += 1
        evaluations = []
        for condition, cond_param in zip(conditions, cond_params):
            evaluation = evaluate_region(
                condition["region"],
                condition["baseline"],
                cond_param["tolerance"],
                cond_param["min_match_ratio"],
            )
            evaluations.append(evaluation)
        elapsed_ms = (time.monotonic() - start) * 1000.0
        last_evals = evaluations
        if on_poll is not None:
            on_poll(evaluations, elapsed_ms, attempts)
        for index, evaluation in enumerate(evaluations):
            if condition_satisfied(evaluation, modes[index]):
                streaks[index] += 1
            else:
                streaks[index] = 0
        if all(streaks[i] >= stable_hits[i] for i in range(len(conditions))):
            return MultiWaitOutcome("matched", elapsed_ms, attempts, evaluations)
        if elapsed_ms >= timeout_ms:
            return MultiWaitOutcome("timeout", elapsed_ms, attempts, evaluations)
        next_at = start + attempts * poll_ms / 1000.0
        now = time.monotonic()
        remaining = min(next_at - now, deadline - now)
        if remaining > 0:
            stop_event.wait(remaining)
