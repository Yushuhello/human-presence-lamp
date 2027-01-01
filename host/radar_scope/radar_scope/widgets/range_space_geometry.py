"""RadarScope 探测范围空间视图的纯几何计算（不依赖 Qt）。

坐标约定：顶视扇形，前方 0° 朝正上方（屏幕 -Y），正角度向右（屏幕 +X），
左右视场边界为 ±FOV_HALF_DEG；距离按 max_cm 线性映射到 radius_px。
"""

from __future__ import annotations

import math

MAX_RANGE_CM = 600.0
MIN_RANGE_CM = 75.0
FOV_HALF_DEG = 60.0
GATE_WIDTH_CM = 75.0
GATE_COUNT = 8

# 扇区轮廓采样步数（每步 5° 左右）
_ARC_STEPS = 24


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def polar_to_xy(angle_deg: float, distance_cm: float, cx: float, cy: float,
                radius_px: float, max_cm: float = MAX_RANGE_CM) -> tuple[float, float]:
    """把极坐标（角度，厘米）映射为屏幕坐标。

    0° 朝正上方/前方，正角度向右；距离被限制在 [0, max_cm]。
    """
    if max_cm <= 0.0 or radius_px <= 0.0:
        return (float(cx), float(cy))
    dist = _clamp(float(distance_cm), 0.0, float(max_cm))
    r = float(radius_px) * dist / float(max_cm)
    rad = math.radians(float(angle_deg))
    return (float(cx) + r * math.sin(rad), float(cy) - r * math.cos(rad))


def sector_polygon(angle_min_deg: float, angle_max_deg: float, distance_cm: float,
                   cx: float, cy: float, radius_px: float,
                   max_cm: float = MAX_RANGE_CM, steps: int = _ARC_STEPS) -> list[tuple[float, float]]:
    """返回扇形多边形顶点：原点 + 从 angle_min 到 angle_max 的圆弧采样点。

    顶点顺序为 [原点, angle_min, ..., angle_max]，适合直接交给 QPolygonF 绘制填充。
    """
    origin = (float(cx), float(cy))
    if distance_cm <= 0.0 or radius_px <= 0.0 or max_cm <= 0.0:
        return [origin]
    a0 = float(angle_min_deg)
    a1 = float(angle_max_deg)
    if a0 > a1:
        a0, a1 = a1, a0
    n = max(1, int(steps))
    points: list[tuple[float, float]] = [origin]
    for i in range(n + 1):
        angle = a0 + (a1 - a0) * i / n
        points.append(polar_to_xy(angle, distance_cm, cx, cy, radius_px, max_cm))
    return points


def gate_radius_px(gate_index: int, radius_px: float, max_cm: float = MAX_RANGE_CM,
                   gate_width_cm: float = GATE_WIDTH_CM) -> float:
    """第 gate_index 条距离门弧（0 起始，0..GATE_COUNT-1）外沿的屏幕半径。

    每条距离门宽 gate_width_cm（默认 75cm）：索引 0 对应第一条弧（75cm），
    索引 7 对应 600cm 外沿；超出范围时饱和到 [0, radius_px]。
    """
    if max_cm <= 0.0 or radius_px <= 0.0 or gate_width_cm <= 0.0:
        return 0.0
    idx = _clamp(int(gate_index), 0, GATE_COUNT - 1)
    distance_cm = min(float(max_cm), (idx + 1) * float(gate_width_cm))
    return float(radius_px) * distance_cm / float(max_cm)
