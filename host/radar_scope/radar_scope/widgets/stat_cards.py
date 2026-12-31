"""RadarScope 统计与状态卡片组件。

包含：PanelCard（主题化圆角卡片基类）、KpiRow（5 张 KPI 卡）、StatusPill
（连接状态药丸）、StateDot、EnergyBar、HealthCard（链路健康 + 模拟灯效）。
"""

from __future__ import annotations

import time
from datetime import datetime

from PyQt5.QtCore import QPointF, QRectF, QSize, Qt, QTimer
from PyQt5.QtGui import (
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt5.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import SwitchButton, ToolTipFilter, ToolTipPosition

from ..models import STATE_BOTH, STATE_MOVING, STATE_NONE, STATE_STATIC
from ..theme import (
    PALETTES,
    mono_font,
    state_color,
    ui_font,
    with_alpha,
)


# --------------------------------------------------------------------------- #
# 公共小工具
# --------------------------------------------------------------------------- #

def frame_totals(stats) -> tuple[int, int, int]:
    """返回 (总帧, 有效帧, 坏帧/resync)。StreamStats.frames 仅统计有效帧。"""
    valid = int(getattr(stats, "frames", 0) or 0)
    bad = int(getattr(stats, "bad_tail", 0) or 0)
    return valid + bad, valid, bad


def format_bytes(value) -> str:
    n = max(0, int(value or 0))
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024.0:.1f} KB"
    return f"{n / (1024.0 * 1024.0):.2f} MB"


def format_clock(epoch_ms: int) -> str:
    """epoch 毫秒 -> HH:MM:SS.mmm。"""
    try:
        ts = int(epoch_ms)
    except (TypeError, ValueError):
        return "—"
    if ts <= 0:
        return "—"
    dt = datetime.fromtimestamp(ts / 1000.0)
    return dt.strftime("%H:%M:%S.") + f"{ts % 1000:03d}"


def _set_label_color(label: QLabel, color: str) -> None:
    if label.property("rs_color") == color:
        return
    label.setProperty("rs_color", color)
    label.setStyleSheet(f"color: {color}; background: transparent;")


def _state_accent_key(state: int) -> str:
    if state == STATE_MOVING:
        return "moving"
    if state == STATE_STATIC:
        return "static"
    if state == STATE_BOTH:
        return "detect"
    return "ok"


# --------------------------------------------------------------------------- #
# 基础卡片
# --------------------------------------------------------------------------- #

class PanelCard(QFrame):
    """主题化圆角卡片：细边、留白，随 palette 即时重绘。"""

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None,
                 radius: int = 14, margins: tuple[int, int, int, int] = (14, 12, 14, 12),
                 spacing: int = 8) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._radius = int(radius)
        self.setFrameShape(QFrame.NoFrame)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(*margins)
        self._layout.setSpacing(int(spacing))

    @property
    def palette_colors(self) -> dict:
        return self._palette

    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        self._on_palette_changed()
        self.update()

    def _on_palette_changed(self) -> None:
        """子类重写以刷新文字/子控件颜色。"""

    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, self._radius, self._radius)
        painter.fillPath(path, QColor(self._palette["card"]))
        painter.setPen(QPen(QColor(self._palette["card_border"]), 1))
        painter.drawPath(path)


class StateDot(QWidget):
    """彩色圆点 + 光环，用于状态卡与模拟灯指示。"""

    def __init__(self, size: int = 16, palette: dict | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._color = QColor(self._palette["text_subtle"])
        self._key: str | None = None
        self._glow = True
        side = max(8, int(size))
        self.setFixedSize(QSize(side, side))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        if self._key is not None:
            self._color = QColor(self._palette[self._key])
        self.update()

    def set_color(self, color, glow: bool = True, key: str | None = None) -> None:
        self._color = QColor(color)
        self._glow = bool(glow)
        self._key = key
        self.update()

    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx, cy = self.width() / 2.0, self.height() / 2.0
        side = float(min(self.width(), self.height()))
        color = self._color
        if self._glow:
            glow = QRadialGradient(QPointF(cx, cy), side * 0.5)
            glow.setColorAt(0.0, with_alpha(color, 120))
            glow.setColorAt(0.55, with_alpha(color, 55))
            glow.setColorAt(1.0, with_alpha(color, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(cx, cy), side * 0.5, side * 0.5)
        ring = QPen(with_alpha(color, 150), 1.2)
        painter.setPen(ring)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(cx, cy), side * 0.34, side * 0.34)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(cx, cy), side * 0.20, side * 0.20)


class EnergyBar(QWidget):
    """0-100 能量条（圆角轨道 + 渐变填充）。"""

    def __init__(self, color_key: str = "moving", palette: dict | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._color_key = color_key
        self._value = 0.0
        self.setFixedHeight(5)
        self.setMinimumWidth(48)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        self.update()

    def set_color_key(self, key: str) -> None:
        self._color_key = key
        self.update()

    def set_value(self, value) -> None:
        try:
            v = float(value)
        except (TypeError, ValueError):
            v = 0.0
        self._value = max(0.0, min(100.0, v))
        self.update()

    def value(self) -> float:
        return self._value

    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        radius = h / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._palette["track"]))
        painter.drawRoundedRect(QRectF(0, 0, w, h), radius, radius)
        if self._value <= 0 or w <= 0:
            return
        base = QColor(self._palette.get(self._color_key, self._palette["accent"]))
        fill_w = max(h, w * self._value / 100.0)
        grad = QLinearGradient(0, 0, fill_w, 0)
        grad.setColorAt(0.0, with_alpha(base, 150))
        grad.setColorAt(1.0, base)
        painter.setBrush(grad)
        painter.drawRoundedRect(QRectF(0, 0, fill_w, h), radius, radius)


# --------------------------------------------------------------------------- #
# 连接状态药丸
# --------------------------------------------------------------------------- #

_PILL_STATE_KEYS = {
    "idle": "text_subtle",
    "ok": "ok",
    "demo": "moving",
    "replay": "static",
    "warn": "detect",
    "connecting": "detect",
    "error": "error",
    "recording": "error",
}


class StatusPill(QWidget):
    """连接状态药丸：圆点 + 文字。"""

    def __init__(self, text: str = "未连接", state: str = "idle",
                 palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._text = str(text)
        self._state = str(state)
        self._font = ui_font(12, QFont.DemiBold)
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        self.update()

    def set_status(self, text: str, state: str) -> None:
        text = str(text)
        state = str(state)
        if text == self._text and state == self._state:
            return
        self._text = text
        self._state = state
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._text

    def state(self) -> str:
        return self._state

    def _color(self) -> QColor:
        key = _PILL_STATE_KEYS.get(self._state, "text_subtle")
        return QColor(self._palette[key])

    def sizeHint(self) -> QSize:
        width = 14 + 9 + 6 + self.fontMetrics().horizontalAdvance(self._text) + 14
        return QSize(max(78, width), 28)

    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        color = self._color()
        w, h = float(self.width()), float(self.height())
        radius = h / 2.0
        painter.setPen(QPen(with_alpha(color, 95), 1))
        painter.setBrush(with_alpha(color, 30))
        painter.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), radius, radius)

        cx, cy = 14.0, h / 2.0
        glow = QRadialGradient(QPointF(cx, cy), 8.0)
        glow.setColorAt(0.0, with_alpha(color, 125))
        glow.setColorAt(1.0, with_alpha(color, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QPointF(cx, cy), 8.0, 8.0)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(cx, cy), 3.6, 3.6)

        text_color = QColor(self._palette["text_muted"] if self._state == "idle" else self._palette["text"])
        painter.setPen(text_color)
        painter.setFont(self._font)
        text_rect = QRectF(24.0, 0.0, w - 30.0, h)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)


# --------------------------------------------------------------------------- #
# KPI 卡片
# --------------------------------------------------------------------------- #

class KpiCard(PanelCard):
    """单张 KPI 卡：标题 + 大号数值/单位 + 副标题 +（可选）能量条。"""

    def __init__(self, title: str, accent_key: str = "accent", unit: str = "",
                 show_bar: bool = False, show_dot: bool = False, mono_value: bool = True,
                 palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(palette=palette, parent=parent, margins=(14, 9, 14, 8), spacing=2)
        self._accent_key = accent_key
        self._unit = unit
        self._show_bar = show_bar
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self._tick = QLabel(self)
        self._tick.setFixedSize(3, 11)
        self.title_label = QLabel(title, self)
        self.title_label.setFont(ui_font(11, QFont.DemiBold))

        title_row = QHBoxLayout()
        title_row.setContentsMargins(0, 0, 0, 0)
        title_row.setSpacing(6)
        title_row.addWidget(self._tick, 0, Qt.AlignmentFlag.AlignVCenter)
        title_row.addWidget(self.title_label)
        title_row.addStretch(1)

        self.dot: StateDot | None = None
        if show_dot:
            self.dot = StateDot(16, self._palette, self)

        self.value_label = QLabel("—", self)
        if mono_value:
            self.value_label.setFont(mono_font(26, QFont.DemiBold))
        else:
            self.value_label.setFont(ui_font(22, QFont.DemiBold))
        self.unit_label = QLabel(unit, self)
        self.unit_label.setFont(ui_font(11))

        value_row = QHBoxLayout()
        value_row.setContentsMargins(0, 0, 0, 0)
        value_row.setSpacing(5)
        if self.dot is not None:
            value_row.addWidget(self.dot, 0, Qt.AlignmentFlag.AlignVCenter)
        value_row.addWidget(self.value_label, 0, Qt.AlignmentFlag.AlignBottom)
        value_row.addWidget(self.unit_label, 0, Qt.AlignmentFlag.AlignBottom)
        value_row.addStretch(1)

        self.sub_label = QLabel("等待数据", self)
        self.sub_label.setFont(ui_font(11))

        self._layout.addLayout(title_row)
        self._layout.addLayout(value_row)
        self._layout.addWidget(self.sub_label)
        if show_bar:
            self.bar: EnergyBar | None = EnergyBar(accent_key, self._palette, self)
            self._layout.addWidget(self.bar)
        else:
            self.bar = None
            spacer = QWidget(self)
            spacer.setFixedHeight(4)
            self._layout.addWidget(spacer)

        self._apply_palette()

    def _on_palette_changed(self) -> None:
        if hasattr(self, "bar") and self.bar is not None:
            self.bar.set_palette(self._palette)
        if hasattr(self, "dot") and self.dot is not None:
            self.dot.set_palette(self._palette)
        if hasattr(self, "title_label"):
            self._apply_palette()

    def _apply_palette(self) -> None:
        self._tick.setStyleSheet(
            f"background: {self._palette[self._accent_key]}; border-radius: 1px;"
        )
        _set_label_color(self.title_label, self._palette["text_muted"])
        _set_label_color(self.unit_label, self._palette["text_muted"])
        _set_label_color(self.sub_label, self._palette["text_subtle"])
        _set_label_color(self.value_label, self._palette["text"])

    def set_value(self, value, sub: str | None = None, unit: str | None = None,
                  value_color: str | None = None, accent_key: str | None = None,
                  energy: float | None = None, dot_color=None, dot_glow: bool = True) -> None:
        self.value_label.setText(str(value))
        if sub is not None:
            self.sub_label.setText(str(sub))
        if unit is not None:
            self.unit_label.setText(str(unit))
        if accent_key is not None and accent_key != self._accent_key:
            self._accent_key = accent_key
            if self.bar is not None:
                self.bar.set_color_key(accent_key)
            self._tick.setStyleSheet(
                f"background: {self._palette[self._accent_key]}; border-radius: 1px;"
            )
        if energy is not None and self.bar is not None:
            self.bar.set_value(energy)
        _set_label_color(self.value_label, value_color or self._palette["text"])
        if self.dot is not None:
            if dot_color is None:
                self.dot.set_color(self._palette["text_subtle"], glow=False)
            elif isinstance(dot_color, str) and dot_color in self._palette:
                self.dot.set_color(self._palette[dot_color], glow=dot_glow, key=dot_color)
            else:
                self.dot.set_color(dot_color, glow=dot_glow)

    def reset(self, sub: str = "等待数据") -> None:
        self.value_label.setText("—")
        self.sub_label.setText(sub)
        _set_label_color(self.value_label, self._palette["text"])
        if self.bar is not None:
            self.bar.set_value(0)
        if self.dot is not None:
            self.dot.set_color(self._palette["text_subtle"], glow=False)


class KpiRow(QWidget):
    """5 张 KPI 卡片：当前状态 / 运动距离 / 静止距离 / 探测距离 / 链路帧率。"""

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._stats = None
        self._conn_state = "idle"
        self._conn_text = "未连接"
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        self.state_card = KpiCard("当前状态", "ok", unit="", show_dot=True, mono_value=False,
                                  palette=self._palette, parent=self)
        self.moving_card = KpiCard("运动距离", "moving", unit="cm", show_bar=True,
                                   palette=self._palette, parent=self)
        self.static_card = KpiCard("静止距离", "static", unit="cm", show_bar=True,
                                   palette=self._palette, parent=self)
        self.detect_card = KpiCard("探测距离", "detect", unit="cm",
                                   palette=self._palette, parent=self)
        self.fps_card = KpiCard("链路帧率", "accent", unit="Hz",
                                palette=self._palette, parent=self)
        self.cards = {
            "state": self.state_card,
            "moving": self.moving_card,
            "static": self.static_card,
            "detect": self.detect_card,
            "fps": self.fps_card,
        }
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        for card in self.cards.values():
            layout.addWidget(card, 1)
        self.reset()

    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        for card in self.cards.values():
            card.set_palette(self._palette)
        self._refresh_connection_hint()
        if self._stats is not None:
            self.update_stats(self._stats)

    def update_sample(self, sample) -> None:
        sc = state_color(self._palette, sample.state)
        self.state_card.set_value(
            sample.state_name,
            sub=f"STATE · {sample.state_en}",
            value_color=sc,
            accent_key=_state_accent_key(sample.state),
            dot_color=_state_accent_key(sample.state),
            dot_glow=sample.state != STATE_NONE,
        )
        self.moving_card.set_value(
            f"{int(sample.moving_cm)}",
            sub="运动目标",
            energy=sample.moving_energy,
        )
        self.static_card.set_value(
            f"{int(sample.static_cm)}",
            sub="静止目标",
            energy=sample.static_energy,
        )
        self.detect_card.set_value(
            f"{int(sample.detect_cm)}",
            sub="综合探测距离",
        )

    def update_stats(self, stats) -> None:
        self._stats = stats
        total, _valid, bad = frame_totals(stats)
        self.fps_card.set_value(
            f"{float(getattr(stats, 'fps', 0.0) or 0.0):.1f}",
            sub=f"总帧 {total:,} · 坏帧 {bad:,}",
        )

    def set_connection(self, text: str, state: str) -> None:
        self._conn_text = str(text)
        self._conn_state = str(state)
        self._refresh_connection_hint()

    def _refresh_connection_hint(self) -> None:
        if self._stats is not None:
            return
        hints = {
            "idle": "未连接",
            "ok": "已连接",
            "demo": "演示模式",
            "replay": "回放模式",
            "warn": "连接异常",
            "error": "链路错误",
        }
        self.fps_card.set_value(
            f"{float(getattr(self._stats, 'fps', 0.0) or 0.0):.1f}" if self._stats else "0.0",
            sub=hints.get(self._conn_state, self._conn_text or "等待数据"),
        )
        if self._stats is None:
            _set_label_color(self.fps_card.value_label, self._palette["text"])

    def reset(self) -> None:
        self._stats = None
        self.state_card.set_value("—", sub="等待数据", value_color=self._palette["text_muted"],
                                  accent_key="ok", dot_color=None)
        self.moving_card.set_value("—", sub="运动目标", energy=0)
        self.static_card.set_value("—", sub="静止目标", energy=0)
        self.detect_card.set_value("—", sub="综合探测距离")
        self.fps_card.set_value("0.0", sub="未连接")
        _set_label_color(self.state_card.value_label, self._palette["text_muted"])


# --------------------------------------------------------------------------- #
# 链路健康卡片 + 模拟灯效
# --------------------------------------------------------------------------- #

class HealthCard(PanelCard):
    """链路健康指标 + 模拟灯效（按 Sample 时间模拟 PIR 灯，5s 保持 / 2s 失联 2Hz 闪烁）。"""

    LAMP_HOLD_MS = 5000
    LINK_LOST_MS = 2000
    BLINK_HALF_MS = 250

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(palette=palette, parent=parent, margins=(14, 10, 14, 10), spacing=6)
        self._stats = None
        self._sim_enabled = False
        self._last_presence_ms: int | None = None
        self._last_frame_ms: int | None = None
        self._clock_ms: int | None = None
        self._local_ref = time.monotonic()
        self._enabled_ms: int | None = None
        self._lamp_state = "disabled"  # disabled | waiting | off | on | lost
        self._lamp_on = False
        self._lamp_text = "模拟灯：关闭"
        self._lamp_color_key = "text_subtle"
        self._lamp_dot_color = QColor(self._palette["text_subtle"])

        self.title_label = QLabel("链路健康", self)
        self.title_label.setFont(ui_font(13, QFont.DemiBold))
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.addWidget(self.title_label)
        header.addStretch(1)
        self._layout.addLayout(header)

        self._metrics: dict[str, tuple[QLabel, QLabel]] = {}
        grid = QGridLayout()
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(4)
        cells = [
            ("fps", "帧率", "0.0 Hz"),
            ("frames", "总帧", "0"),
            ("valid", "有效帧", "0"),
            ("bad", "坏帧 / resync", "0 / 0"),
            ("bytes", "接收字节", "0 B"),
            ("last", "最后帧", "—"),
        ]
        for idx, (key, label_text, value_text) in enumerate(cells):
            row, col = divmod(idx, 3)
            cell = QVBoxLayout()
            cell.setContentsMargins(0, 0, 0, 0)
            cell.setSpacing(0)
            name_label = QLabel(label_text, self)
            name_label.setFont(ui_font(10))
            value_label = QLabel(value_text, self)
            value_label.setFont(mono_font(12, QFont.DemiBold))
            cell.addWidget(name_label)
            cell.addWidget(value_label)
            grid.addLayout(cell, row, col)
            self._metrics[key] = (name_label, value_label)
        self._metrics["bad"][1].setToolTip("坏帧数 / resync 丢弃字节数")
        self._layout.addLayout(grid)
        self._layout.addStretch(1)

        self._divider = QFrame(self)
        self._divider.setFixedHeight(1)
        self._divider.setFrameShape(QFrame.NoFrame)
        self._layout.addWidget(self._divider)

        lamp_row = QHBoxLayout()
        lamp_row.setContentsMargins(0, 0, 0, 0)
        lamp_row.setSpacing(6)
        self.lamp_title = QLabel("模拟灯效", self)
        self.lamp_title.setFont(ui_font(12))
        self.lamp_switch = SwitchButton(self)
        self.lamp_switch.setOnText("开")
        self.lamp_switch.setOffText("关")
        self.lamp_switch.setChecked(False)
        self.lamp_switch.setToolTip("按 Sample 时间模拟：有人立即亮并保持 5s；2s 无有效帧失联 2Hz 闪烁")
        self.lamp_switch.installEventFilter(
            ToolTipFilter(self.lamp_switch, 350, ToolTipPosition.TOP)
        )
        self.lamp_dot = StateDot(14, self._palette, self)
        self.lamp_dot.set_color(self._palette["text_subtle"], glow=False, key="text_subtle")
        self.lamp_status = QLabel(self._lamp_text, self)
        self.lamp_status.setFont(ui_font(11))
        lamp_row.addWidget(self.lamp_title)
        lamp_row.addWidget(self.lamp_switch)
        lamp_row.addStretch(1)
        lamp_row.addWidget(self.lamp_dot)
        lamp_row.addWidget(self.lamp_status)
        self._layout.addLayout(lamp_row)

        self._lamp_timer = QTimer(self)
        self._lamp_timer.setInterval(100)
        self._lamp_timer.timeout.connect(self._on_lamp_tick)
        self.lamp_switch.checkedChanged.connect(self._on_sim_toggled)

        self._apply_palette()
        self._apply_lamp_visual()

    # ---- 主题 ----
    def _on_palette_changed(self) -> None:
        self.lamp_dot.set_palette(self._palette)
        self._apply_palette()
        self._apply_lamp_visual()

    def _apply_palette(self) -> None:
        _set_label_color(self.title_label, self._palette["text"])
        _set_label_color(self.lamp_title, self._palette["text_muted"])
        for name_label, value_label in self._metrics.values():
            _set_label_color(name_label, self._palette["text_subtle"])
            _set_label_color(value_label, self._palette["text"])
        self._divider.setStyleSheet(f"background: {self._palette['border']}; border: none;")

    def _set_metric(self, key: str, text: str) -> None:
        _name_label, value_label = self._metrics[key]
        if value_label.text() != text:
            value_label.setText(text)

    # ---- 指标 ----
    def update_stats(self, stats) -> None:
        self._stats = stats
        total, valid, bad = frame_totals(stats)
        junk = int(getattr(stats, "junk_bytes", 0) or 0)
        self._set_metric("fps", f"{float(getattr(stats, 'fps', 0.0) or 0.0):.1f} Hz")
        self._set_metric("frames", f"{total:,}")
        self._set_metric("valid", f"{valid:,}")
        self._set_metric("bad", f"{bad:,} / {junk:,}")
        self._set_metric("bytes", format_bytes(getattr(stats, "bytes_in", 0)))

    def reset(self) -> None:
        self._stats = None
        self._last_frame_ms = None
        self._last_presence_ms = None
        self._set_metric("fps", "0.0 Hz")
        self._set_metric("frames", "0")
        self._set_metric("valid", "0")
        self._set_metric("bad", "0 / 0")
        self._set_metric("bytes", "0 B")
        self._set_metric("last", "—")
        if self._sim_enabled:
            now = int(time.time() * 1000)
            self._enabled_ms = now
            self._clock_ms = now
            self._local_ref = time.monotonic()
            self._set_lamp("waiting", False)
        else:
            self._set_lamp("disabled", False)

    # ---- 样本 / 模拟灯 ----
    def add_sample(self, sample, now_ms: int | None = None) -> None:
        ts = int(getattr(sample, "timestamp_ms", 0) or 0)
        now = int(now_ms) if now_ms is not None else ts
        if now <= 0:
            now = int(time.time() * 1000)
        self._last_frame_ms = now
        self._clock_ms = now
        self._local_ref = time.monotonic()
        state = int(getattr(sample, "state", 0) or 0)
        if state != STATE_NONE:
            self._last_presence_ms = now
        self._set_metric("last", format_clock(ts if ts > 0 else now))
        if self._sim_enabled:
            self._update_lamp(now)

    @property
    def lamp_state(self) -> str:
        return self._lamp_state

    @property
    def lamp_on(self) -> bool:
        return self._lamp_on

    @property
    def simulation_enabled(self) -> bool:
        return self._sim_enabled

    def _on_sim_toggled(self, checked: bool) -> None:
        self._sim_enabled = bool(checked)
        if self._sim_enabled:
            if self._last_frame_ms is not None:
                base = self._last_frame_ms + int((time.monotonic() - self._local_ref) * 1000.0)
            else:
                base = int(time.time() * 1000)
                self._enabled_ms = base
            self._clock_ms = base
            self._local_ref = time.monotonic()
            self._lamp_timer.start()
            self._update_lamp(base)
        else:
            self._lamp_timer.stop()
            self._set_lamp("disabled", False)

    def _on_lamp_tick(self) -> None:
        if not self._sim_enabled:
            return
        if self._clock_ms is None:
            self._clock_ms = int(time.time() * 1000)
            self._local_ref = time.monotonic()
        now = self._clock_ms + int((time.monotonic() - self._local_ref) * 1000.0)
        self._update_lamp(now)

    def _update_lamp(self, now: int) -> None:
        if not self._sim_enabled:
            return
        last_frame = self._last_frame_ms
        if last_frame is None:
            enabled_ms = self._enabled_ms if self._enabled_ms is not None else now
            if now - enabled_ms >= self.LINK_LOST_MS:
                on = (now // self.BLINK_HALF_MS) % 2 == 0
                self._set_lamp("lost", on)
            else:
                self._set_lamp("waiting", False)
            return
        if now - last_frame >= self.LINK_LOST_MS:
            on = (now // self.BLINK_HALF_MS) % 2 == 0
            self._set_lamp("lost", on)
            return
        last_presence = self._last_presence_ms
        on = last_presence is not None and (now - last_presence) < self.LAMP_HOLD_MS
        self._set_lamp("on" if on else "off", on)

    def _set_lamp(self, state: str, on: bool) -> None:
        if state == self._lamp_state and on == self._lamp_on:
            return
        self._lamp_state = state
        self._lamp_on = on
        self._apply_lamp_visual()

    def _apply_lamp_visual(self) -> None:
        p = self._palette
        if self._lamp_state == "on":
            text = "模拟灯：亮"
            color_key = "detect"
            dot_color = QColor(p["detect"])
            glow = True
        elif self._lamp_state == "off":
            text = "模拟灯：灭"
            color_key = "text_muted"
            dot_color = QColor(p["text_subtle"])
            glow = False
        elif self._lamp_state == "lost":
            text = "模拟灯：失联闪烁"
            color_key = "error"
            if self._lamp_on:
                dot_color = QColor(p["error"])
                glow = True
            else:
                dot_color = with_alpha(QColor(p["error"]), 70)
                glow = False
        elif self._lamp_state == "waiting":
            text = "模拟灯：等待数据"
            color_key = "text_subtle"
            dot_color = QColor(p["text_subtle"])
            glow = False
        else:
            text = "模拟灯：关闭"
            color_key = "text_subtle"
            dot_color = QColor(p["text_subtle"])
            glow = False
        self._lamp_text = text
        self._lamp_color_key = color_key
        self.lamp_status.setText(text)
        _set_label_color(self.lamp_status, p[color_key])
        self.lamp_dot.set_color(dot_color, glow=glow)
