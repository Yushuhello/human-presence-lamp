"""RadarScope 共享数据模型（主代理定义契约，供数据层/界面层共用）。"""

from __future__ import annotations

from dataclasses import dataclass

STATE_NONE = 0
STATE_MOVING = 1
STATE_STATIC = 2
STATE_BOTH = 3

STATE_NAMES: dict[int, str] = {
    STATE_NONE: "无人",
    STATE_MOVING: "运动",
    STATE_STATIC: "静止",
    STATE_BOTH: "运动+静止",
}
STATE_EN_NAMES: dict[int, str] = {
    STATE_NONE: "NONE",
    STATE_MOVING: "MOVING",
    STATE_STATIC: "STATIC",
    STATE_BOTH: "BOTH",
}


@dataclass
class Sample:
    """一帧 LD2410C 解析结果（含主机接收时间与完整原始帧）。"""

    timestamp_ms: int      # 主机时间（epoch ms）
    state: int             # 0 无人 / 1 运动 / 2 静止 / 3 运动+静止
    moving_cm: int
    moving_energy: int
    static_cm: int
    static_energy: int
    detect_cm: int
    raw_hex: str = ""      # 完整 LD2410C 原始帧 hex（含帧头/长度/帧尾）

    @property
    def state_name(self) -> str:
        return STATE_NAMES.get(self.state, "未知")

    @property
    def state_en(self) -> str:
        return STATE_EN_NAMES.get(self.state, "?")

    def to_row(self) -> dict:
        """CSV 录制字段（与 recorder CSV_COLUMNS 对齐）。"""
        from datetime import datetime
        iso = datetime.fromtimestamp(self.timestamp_ms / 1000.0).isoformat(timespec="milliseconds")
        return {
            "timestamp_ms": self.timestamp_ms,
            "iso_time": iso,
            "state": self.state,
            "state_name": self.state_name,
            "moving_cm": self.moving_cm,
            "moving_energy": self.moving_energy,
            "static_cm": self.static_cm,
            "static_energy": self.static_energy,
            "detect_cm": self.detect_cm,
            "raw_hex": self.raw_hex,
        }


@dataclass
class StreamStats:
    """链路统计（由数据源或解析器更新）。"""

    bytes_in: int = 0
    frames: int = 0
    bad_tail: int = 0
    junk_bytes: int = 0
    fps: float = 0.0
