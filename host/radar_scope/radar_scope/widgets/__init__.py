"""RadarScope 界面组件包（相对导入）。"""

from .charts import ChartsPanel, MAX_SAMPLES, WINDOW_OPTIONS, WINDOW_SECONDS
from .frame_table import (
    COLUMN_HEADERS,
    FrameDetailDialog,
    FrameTable,
    MAX_TABLE_ROWS,
    format_full_time,
    pretty_hex,
)
from .playback_bar import (
    BAUD_OPTIONS,
    DEFAULT_BAUD,
    SPEED_OPTIONS,
    PlaybackBar,
    format_mmss,
)
from .proximity_view import ProximityView
from .stat_cards import (
    EnergyBar,
    HealthCard,
    KpiCard,
    KpiRow,
    PanelCard,
    StateDot,
    StatusPill,
    format_bytes,
    format_clock,
    frame_totals,
)

__all__ = [
    "BAUD_OPTIONS",
    "COLUMN_HEADERS",
    "ChartsPanel",
    "DEFAULT_BAUD",
    "EnergyBar",
    "FrameDetailDialog",
    "FrameTable",
    "HealthCard",
    "KpiCard",
    "KpiRow",
    "MAX_SAMPLES",
    "MAX_TABLE_ROWS",
    "PanelCard",
    "PlaybackBar",
    "ProximityView",
    "SPEED_OPTIONS",
    "StateDot",
    "StatusPill",
    "WINDOW_OPTIONS",
    "WINDOW_SECONDS",
    "format_bytes",
    "format_clock",
    "format_full_time",
    "format_mmss",
    "frame_totals",
    "pretty_hex",
]
