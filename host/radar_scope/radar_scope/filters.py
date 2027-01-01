"""RadarScope 样本降噪：距离中值滤波 + 能量 EMA + 状态去抖。

设计目标
--------
* 抑制 LD2410C 距离/能量输出的逐帧抖动（实测距离相邻帧可跳 ±20 cm）；
* 用中值窗口剔除 1~2 帧尖刺（脉冲噪声），同时不把真实目标移动完全抹平；
* 能量先中值再做指数滑动平均（EMA），让能量曲线平滑；
* 状态采用连续确认去抖：只有新状态连续出现 ``state_confirm`` 帧才切换，
  避免“无人/运动”单帧翻转造成 LED 抖动；
* 输出的 ``Sample`` 保留原时间戳与 ``raw_hex``（外部原始帧不变），
  RadarScope 的原始帧表与 CSV 录制仍然保存原始值。

所有参数默认值均可通过构造参数调整，窗口为 >=1 的整数（推荐奇数）。
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from statistics import median

from .models import STATE_NONE, Sample

DEFAULT_DISTANCE_WINDOW = 5
DEFAULT_ENERGY_WINDOW = 5
DEFAULT_ENERGY_ALPHA = 0.35
DEFAULT_STATE_CONFIRM = 3


@dataclass
class FilterConfig:
    """降噪参数（默认值即 RadarScope 界面开关使用的参数）。"""

    distance_window: int = DEFAULT_DISTANCE_WINDOW
    energy_window: int = DEFAULT_ENERGY_WINDOW
    energy_alpha: float = DEFAULT_ENERGY_ALPHA
    state_confirm: int = DEFAULT_STATE_CONFIRM

    def __post_init__(self) -> None:
        self.distance_window = max(1, int(self.distance_window))
        self.energy_window = max(1, int(self.energy_window))
        self.energy_alpha = min(1.0, max(0.0, float(self.energy_alpha)))
        self.state_confirm = max(1, int(self.state_confirm))


def _as_int(value, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return int(default)


def _clamp_energy(value) -> int:
    return max(0, min(100, _as_int(value, 0)))


def _median_int(values) -> int:
    """对数值序列取中值并四舍五入为整数（空序列返回 0）。"""
    if not values:
        return 0
    return int(round(median(values)))


class SampleFilter:
    """有状态的样本降噪器：按时间顺序 ``process(sample)``，返回新的 ``Sample``。"""

    def __init__(self, config: FilterConfig | None = None) -> None:
        self.config = config or FilterConfig()
        cfg = self.config
        self._moving_hist: deque[int] = deque(maxlen=cfg.distance_window)
        self._static_hist: deque[int] = deque(maxlen=cfg.distance_window)
        self._detect_hist: deque[int] = deque(maxlen=cfg.distance_window)
        self._moving_energy_hist: deque[int] = deque(maxlen=cfg.energy_window)
        self._static_energy_hist: deque[int] = deque(maxlen=cfg.energy_window)
        self._moving_ema: float | None = None
        self._static_ema: float | None = None
        self._state: int | None = None
        self._candidate_state: int | None = None
        self._candidate_count: int = 0

    # ------------------------------------------------------------ 公开接口
    def reset(self) -> None:
        """清空历史（切换数据源 / 清空日志 / 回放跳转时调用）。"""
        for hist in (
            self._moving_hist,
            self._static_hist,
            self._detect_hist,
            self._moving_energy_hist,
            self._static_energy_hist,
        ):
            hist.clear()
        self._moving_ema = None
        self._static_ema = None
        self._state = None
        self._candidate_state = None
        self._candidate_count = 0

    def process(self, sample: Sample) -> Sample:
        """降噪一帧，返回新的 ``Sample``（不修改入参）。"""
        cfg = self.config
        state_in = _as_int(getattr(sample, "state", STATE_NONE), STATE_NONE)
        moving_cm = max(0, _as_int(getattr(sample, "moving_cm", 0)))
        static_cm = max(0, _as_int(getattr(sample, "static_cm", 0)))
        detect_cm = max(0, _as_int(getattr(sample, "detect_cm", 0)))
        moving_energy = _clamp_energy(getattr(sample, "moving_energy", 0))
        static_energy = _clamp_energy(getattr(sample, "static_energy", 0))

        self._moving_hist.append(moving_cm)
        self._static_hist.append(static_cm)
        self._detect_hist.append(detect_cm)
        self._moving_energy_hist.append(moving_energy)
        self._static_energy_hist.append(static_energy)

        out_moving_cm = _median_int(self._moving_hist)
        out_static_cm = _median_int(self._static_hist)
        out_detect_cm = _median_int(self._detect_hist)

        out_moving_energy, self._moving_ema = self._smooth_energy(
            self._moving_energy_hist, self._moving_ema, cfg.energy_alpha
        )
        out_static_energy, self._static_ema = self._smooth_energy(
            self._static_energy_hist, self._static_ema, cfg.energy_alpha
        )

        out_state = self._debounce_state(state_in)

        result = Sample(
            timestamp_ms=sample.timestamp_ms,
            state=out_state,
            moving_cm=out_moving_cm,
            moving_energy=out_moving_energy,
            static_cm=out_static_cm,
            static_energy=out_static_energy,
            detect_cm=out_detect_cm,
            raw_hex=str(getattr(sample, "raw_hex", "") or ""),
        )
        # ReplaySource 等会给 Sample 动态挂 rel_ms，保留它以便下游按相对时间使用。
        if hasattr(sample, "rel_ms"):
            try:
                result.rel_ms = sample.rel_ms  # type: ignore[attr-defined]
            except Exception:
                pass
        return result

    # ------------------------------------------------------------ 内部实现
    @staticmethod
    def _smooth_energy(hist: deque[int], ema: float | None, alpha: float) -> tuple[int, float]:
        med = float(_median_int(hist))
        if ema is None:
            ema = med
        else:
            ema = alpha * med + (1.0 - alpha) * ema
        return _clamp_energy(int(round(ema))), ema

    def _debounce_state(self, raw_state: int) -> int:
        """连续确认状态切换；返回当前稳定状态。"""
        confirm = self.config.state_confirm
        if self._state is None:
            self._state = raw_state
            self._candidate_state = raw_state
            self._candidate_count = 0
            return self._state
        if raw_state == self._state:
            self._candidate_state = raw_state
            self._candidate_count = 0
            return self._state
        if raw_state == self._candidate_state:
            self._candidate_count += 1
        else:
            self._candidate_state = raw_state
            self._candidate_count = 1
        if self._candidate_count >= confirm:
            self._state = raw_state
            self._candidate_count = 0
        return int(self._state)
