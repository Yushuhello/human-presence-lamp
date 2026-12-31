"""RadarScope 邻近态势雷达视图（自绘 QWidget）。

半圆/同心弧 0-600cm 刻度；运动/静止目标点按真实距离落在对应弧上；
探测距离弧高亮琥珀；空闲时带轻呼吸动效；深/浅主题即时刷新；
右上角 HUD 显示探测距离与状态文字。
"""

from __future__ import annotations

import math

from PyQt5.QtCore import QPointF, QRectF, Qt, QTimer
from PyQt5.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt5.QtWidgets import QSizePolicy, QWidget

from ..models import STATE_BOTH, STATE_MOVING, STATE_NONE, STATE_STATIC, STATE_NAMES
from ..theme import PALETTES, mono_font, state_color, ui_font, with_alpha

MAX_DISTANCE_CM = 600.0


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


class ProximityView(QWidget):
    """右侧空间态势图：距离弧 + 目标点 + 大号读数。"""

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._has_sample = False
        self._state = STATE_NONE
        self._moving_cm = 0
        self._moving_energy = 0
        self._static_cm = 0
        self._static_energy = 0
        self._detect_cm = 0
        self._phase = 0.0
        self.setMinimumSize(250, 160)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._on_tick)

    # ---- 生命周期 ----
    def showEvent(self, a0) -> None:
        super().showEvent(a0)
        self._timer.start()

    def hideEvent(self, a0) -> None:
        self._timer.stop()
        super().hideEvent(a0)

    def _on_tick(self) -> None:
        self._phase = (self._phase + 0.033) % 2.0
        self.update()

    # ---- 公开接口 ----
    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        self.update()

    def set_sample(self, sample) -> None:
        self._has_sample = True
        self._state = int(getattr(sample, "state", 0) or 0)
        self._moving_cm = max(0, int(getattr(sample, "moving_cm", 0) or 0))
        self._moving_energy = max(0, int(getattr(sample, "moving_energy", 0) or 0))
        self._static_cm = max(0, int(getattr(sample, "static_cm", 0) or 0))
        self._static_energy = max(0, int(getattr(sample, "static_energy", 0) or 0))
        self._detect_cm = max(0, int(getattr(sample, "detect_cm", 0) or 0))
        self.update()

    def clear(self) -> None:
        self._has_sample = False
        self._state = STATE_NONE
        self._moving_cm = 0
        self._moving_energy = 0
        self._static_cm = 0
        self._static_energy = 0
        self._detect_cm = 0
        self.update()

    # ---- 绘制 ----
    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        if w < 40 or h < 40:
            return
        p = self._palette
        card = QColor(p["card"])
        border = QColor(p["card_border"])
        text = QColor(p["text"])
        muted = QColor(p["text_muted"])
        subtle = QColor(p["text_subtle"])
        moving = QColor(p["moving"])
        static = QColor(p["static"])
        detect = QColor(p["detect"])
        ok = QColor(p["ok"])

        card_path = QPainterPath()
        card_path.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 14, 14)
        painter.fillPath(card_path, card)
        painter.save()
        painter.setClipPath(card_path)

        cx = w / 2.0
        cy = h - 22.0
        radius = min(w / 2.0 - 26.0, cy - 38.0)
        if radius < 28.0:
            radius = max(20.0, min(w, h) / 3.5)

        # 背景柔光
        halo = QRadialGradient(QPointF(cx, cy), radius * 1.15)
        halo.setColorAt(0.0, with_alpha(moving, 26))
        halo.setColorAt(0.55, with_alpha(static, 12))
        halo.setColorAt(1.0, with_alpha(moving, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(halo)
        painter.drawEllipse(QPointF(cx, cy), radius * 1.15, radius * 1.15)

        # 基线
        painter.setPen(QPen(with_alpha(border, 210), 1.0))
        painter.drawLine(QPointF(cx - radius - 8, cy), QPointF(cx + radius + 8, cy))

        # 同心弧 100..600cm
        ring_font = ui_font(9, QFont.Normal)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for i in range(1, 7):
            r = radius * i / 6.0
            outer = i == 6
            pen = QPen(with_alpha(border, 230 if outer else 150), 1.3 if outer else 1.0)
            painter.setPen(pen)
            painter.drawArc(QRectF(cx - r, cy - r, 2 * r, 2 * r), 0, 180 * 16)

        # 距离刻度（135° 对角线上，避免和中心读数重叠）
        label_step = 100 if radius >= 135 else 200
        for dist in range(label_step, 601, label_step):
            r = radius * dist / 600.0
            lx = cx - r * math.cos(math.radians(45))
            ly = cy - r * math.sin(math.radians(45))
            label = f"{dist}cm" if dist == 600 else f"{dist}"
            self._draw_tag(painter, lx, ly, label, ring_font, subtle, card, pad_x=3.0, pad_y=1.0)

        # 空闲轻呼吸弧
        idle = (not self._has_sample) or self._state == STATE_NONE
        breath = 0.5 + 0.5 * math.sin(self._phase * math.pi)
        if idle:
            r_b = radius * (0.26 + 0.56 * breath)
            pen = QPen(with_alpha(ok if self._has_sample else moving, int(85 * (1.0 - breath * 0.65))), 1.5)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawArc(QRectF(cx - r_b, cy - r_b, 2 * r_b, 2 * r_b), 0, 180 * 16)

        # 探测弧高亮（琥珀）
        if self._has_sample and self._detect_cm > 0:
            r_d = radius * _clamp(self._detect_cm, 0.0, MAX_DISTANCE_CM) / MAX_DISTANCE_CM
            arc_rect = QRectF(cx - r_d, cy - r_d, 2 * r_d, 2 * r_d)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(with_alpha(detect, 46), 11.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, 0, 180 * 16)
            painter.setPen(QPen(with_alpha(detect, 135), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, 0, 180 * 16)
            painter.setPen(QPen(detect, 4.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            painter.drawArc(arc_rect, 58 * 16, 64 * 16)

            # 正上方探测点
            mx, my = cx, cy - r_d
            self._draw_glow_dot(painter, mx, my, detect, 4.0, 13.0, 125)

        # 运动 / 静止目标点（分开在左右两侧，避开右上角读数面板）
        if self._has_sample and self._state in (STATE_MOVING, STATE_BOTH) and self._moving_cm > 0:
            self._draw_target(painter, cx, cy, radius, 150.0, self._moving_cm, moving,
                              f"{self._moving_cm} cm", self._moving_energy, text, card)
        if self._has_sample and self._state in (STATE_STATIC, STATE_BOTH) and self._static_cm > 0:
            self._draw_target(painter, cx, cy, radius, 30.0, self._static_cm, static,
                              f"{self._static_cm} cm", self._static_energy, text, card)

        # 原点
        origin_glow_r = 10.0 + (3.0 * breath if idle else 0.0)
        grad = QRadialGradient(QPointF(cx, cy), origin_glow_r)
        grad.setColorAt(0.0, with_alpha(moving, 150))
        grad.setColorAt(1.0, with_alpha(moving, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx, cy), origin_glow_r, origin_glow_r)
        painter.setPen(QPen(with_alpha(moving, 140), 1.0))
        painter.setBrush(moving)
        painter.drawEllipse(QPointF(cx, cy), 3.4, 3.4)

        # 右上角读数面板（避开中心弧顶与目标点）
        self._draw_readout(painter, w, text, muted, subtle, card)

        # 顶部标题
        title_font = ui_font(13, QFont.DemiBold)
        painter.setFont(title_font)
        painter.setPen(text)
        painter.drawText(QRectF(16, 10, w - 120, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "雷达态势")
        small_font = ui_font(10)
        painter.setFont(small_font)
        painter.setPen(subtle)
        painter.drawText(QRectF(w - 116, 10, 100, 20), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "0 – 600 cm")

        painter.restore()
        # 卡片细边
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(card_path)

    # ---- 内部绘制辅助 ----
    def _draw_tag(self, painter: QPainter, x: float, y: float, text: str, font: QFont,
                  color: QColor, bg: QColor, pad_x: float = 4.0, pad_y: float = 1.5,
                  align_center: bool = True) -> None:
        painter.setFont(font)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        rx = x - tw / 2.0 - pad_x if align_center else x - pad_x
        ry = y - th / 2.0 - pad_y
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(with_alpha(bg, 225))
        painter.drawRoundedRect(QRectF(rx, ry, tw + 2 * pad_x, th + 2 * pad_y), 4, 4)
        painter.setPen(color)
        painter.drawText(QRectF(rx + pad_x, ry + pad_y, tw + 1, th), Qt.AlignmentFlag.AlignCenter, text)

    def _draw_glow_dot(self, painter: QPainter, x: float, y: float, color: QColor,
                       core_r: float, halo_r: float, halo_alpha: int) -> None:
        grad = QRadialGradient(QPointF(x, y), halo_r)
        grad.setColorAt(0.0, with_alpha(color, halo_alpha))
        grad.setColorAt(0.5, with_alpha(color, int(halo_alpha * 0.45)))
        grad.setColorAt(1.0, with_alpha(color, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(x, y), halo_r, halo_r)
        painter.setPen(QPen(with_alpha(color, 160), 1.0))
        painter.setBrush(color)
        painter.drawEllipse(QPointF(x, y), core_r, core_r)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(with_alpha(QColor("#FFFFFF"), 165))
        painter.drawEllipse(QPointF(x - core_r * 0.28, y - core_r * 0.28), core_r * 0.34, core_r * 0.34)

    def _draw_target(self, painter: QPainter, cx: float, cy: float, radius: float,
                     angle_deg: float, dist_cm: int, color: QColor, label: str,
                     energy: int, text_color: QColor, card: QColor) -> None:
        r = radius * _clamp(float(dist_cm), 0.0, MAX_DISTANCE_CM) / MAX_DISTANCE_CM
        theta = math.radians(angle_deg)
        x = cx + r * math.cos(theta)
        y = cy - r * math.sin(theta)
        pulse = 0.5 + 0.5 * math.sin(self._phase * math.pi)
        halo_r = 15.0 + 3.0 * pulse
        grad = QRadialGradient(QPointF(x, y), halo_r)
        grad.setColorAt(0.0, with_alpha(color, 145))
        grad.setColorAt(0.45, with_alpha(color, 72))
        grad.setColorAt(1.0, with_alpha(color, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(x, y), halo_r, halo_r)
        painter.setPen(QPen(with_alpha(color, 170), 1.2))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(x, y), 7.0 + 1.4 * pulse, 7.0 + 1.4 * pulse)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(x, y), 4.6, 4.6)
        painter.setBrush(with_alpha(QColor("#FFFFFF"), 190))
        painter.drawEllipse(QPointF(x - 1.2, y - 1.2), 1.5, 1.5)

        # 距离小标签（贴靠目标点上方，避免超出面板）
        w = float(self.width())
        h = float(self.height())
        label_font = ui_font(10, QFont.DemiBold)
        fm = QFontMetrics(label_font)
        tw = fm.horizontalAdvance(label)
        th = fm.height()
        lx = _clamp(x, 18.0 + tw / 2.0, w - 18.0 - tw / 2.0)
        ly = _clamp(y - 18.0, 42.0, h - 26.0)
        painter.setFont(label_font)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(with_alpha(card, 215))
        painter.drawRoundedRect(QRectF(lx - tw / 2.0 - 5, ly - th / 2.0 - 1, tw + 10, th + 2), 4, 4)
        painter.setPen(color)
        painter.drawText(QRectF(lx - tw / 2.0 - 3, ly - th / 2.0, tw + 6, th), Qt.AlignmentFlag.AlignCenter, label)

    def _draw_readout(self, painter: QPainter, w: float,
                      text: QColor, muted: QColor, subtle: QColor, card: QColor) -> None:
        p = self._palette
        box_w = min(158.0, w - 28.0)
        box_h = 72.0
        box_left = w - 14.0 - box_w
        box_top = 36.0
        box_rect = QRectF(box_left, box_top, box_w, box_h)

        painter.setPen(QPen(with_alpha(QColor(p["card_border"]), 235), 1.0))
        painter.setBrush(with_alpha(card, 235))
        painter.drawRoundedRect(box_rect, 12, 12)

        # 顶部小标题
        cap_font = ui_font(10)
        painter.setFont(cap_font)
        painter.setPen(subtle)
        caption = "探测距离" if self._has_sample else "雷达待机"
        painter.drawText(QRectF(box_left, box_top + 4, box_w, 14), Qt.AlignmentFlag.AlignCenter, caption)

        # 大号读数
        value_text = str(self._detect_cm) if self._has_sample else "—"
        num_font = mono_font(24, QFont.DemiBold)
        unit_font = ui_font(11)
        fm_num = QFontMetrics(num_font)
        fm_unit = QFontMetrics(unit_font)
        num_w = fm_num.horizontalAdvance(value_text)
        unit_w = fm_unit.horizontalAdvance("cm") if self._has_sample else 0
        gap = 4 if self._has_sample else 0
        total = num_w + gap + unit_w
        box_cx = box_left + box_w / 2.0
        x0 = box_cx - total / 2.0
        baseline = box_top + 42.0
        painter.setFont(num_font)
        painter.setPen(text if self._has_sample else muted)
        painter.drawText(QPointF(x0, baseline), value_text)
        if self._has_sample:
            painter.setFont(unit_font)
            painter.setPen(muted)
            painter.drawText(QPointF(x0 + num_w + gap, baseline - 1.0), "cm")

        # 状态行（圆点 + 文字）
        state_font = ui_font(12, QFont.DemiBold)
        painter.setFont(state_font)
        fm_state = QFontMetrics(state_font)
        if self._has_sample:
            state_name = STATE_NAMES.get(self._state, "未知")
            s_color = QColor(state_color(p, self._state))
        else:
            state_name = "等待数据"
            s_color = subtle
        state_w = fm_state.horizontalAdvance(state_name)
        dot_r = 3.4
        gap2 = 6.0
        total_s = dot_r * 2 + gap2 + state_w
        sx = box_cx - total_s / 2.0
        sy = box_top + 59.0
        grad = QRadialGradient(QPointF(sx + dot_r, sy), 8.0)
        grad.setColorAt(0.0, with_alpha(s_color, 125))
        grad.setColorAt(1.0, with_alpha(s_color, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(sx + dot_r, sy), 8.0, 8.0)
        painter.setBrush(s_color)
        painter.drawEllipse(QPointF(sx + dot_r, sy), dot_r, dot_r)
        painter.setPen(s_color)
        painter.setFont(state_font)
        painter.drawText(QRectF(sx + dot_r * 2 + gap2, sy - 9, state_w + 4, 18),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, state_name)
