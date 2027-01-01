"""RadarScope 探测范围空间视图（纯 QPainter 自绘 QWidget）。

顶视扇形展示 LD2410C 的 ±60°、0.75–6 m 探测范围：每 0.75 m 一条距离门弧，
0–0.75 m 近场盲区淡出；运动/静止/探测目标只按距离画成扇形距离带与弧光，
不伪造方位角（LD2410C 仅测距，不测方位）。空闲时带轻呼吸与扫描线动效。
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
    QPolygonF,
    QRadialGradient,
)
from PyQt5.QtWidgets import QSizePolicy, QWidget

from ..models import STATE_BOTH, STATE_MOVING, STATE_NAMES, STATE_NONE, STATE_STATIC
from ..theme import PALETTES, mono_font, state_color, ui_font, with_alpha
from .range_space_geometry import (
    FOV_HALF_DEG,
    GATE_COUNT,
    GATE_WIDTH_CM,
    MAX_RANGE_CM,
    MIN_RANGE_CM,
    gate_radius_px,
    polar_to_xy,
    sector_polygon,
)

_TITLE = "探测范围空间"
_SPEC_TEXT = "LD2410C · ±60° · 0.75–6 m · 9 距离门(0.75 m)"
_FOOTNOTE = "仅测距，不测方位：目标按距离带显示"
_BLIND_TEXT = "盲区 0–0.75 m"
_HEADER_TOP = 54.0
_BOTTOM_RESERVE = 30.0
_ARC_STEPS = 24
# QPainter.drawArc：Qt 0° 在 3 点方向、逆时针为正；本图 0° 朝上，
# 因此 ±60° 扇区对应 Qt 起始角 30°、跨度 120°。
_QT_START_DEG = 90.0 - FOV_HALF_DEG
_QT_SPAN_DEG = 2.0 * FOV_HALF_DEG


def _clamp(value: float, low: float, high: float) -> float:
    return low if value < low else high if value > high else value


def _safe_int(value, default: int = 0) -> int:
    try:
        return int(value if value is not None else default)
    except (TypeError, ValueError):
        return default


class RangeSpaceView(QWidget):
    """探测范围空间可视化卡片：顶视扇形 + 距离门 + 距离带目标。"""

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
        self.setMinimumSize(320, 240)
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
        self._state = _safe_int(getattr(sample, "state", STATE_NONE))
        self._moving_cm = max(0, _safe_int(getattr(sample, "moving_cm", 0)))
        self._moving_energy = max(0, _safe_int(getattr(sample, "moving_energy", 0)))
        self._static_cm = max(0, _safe_int(getattr(sample, "static_cm", 0)))
        self._static_energy = max(0, _safe_int(getattr(sample, "static_energy", 0)))
        self._detect_cm = max(0, _safe_int(getattr(sample, "detect_cm", 0)))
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
        if not painter.isActive():
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        w, h = float(self.width()), float(self.height())
        if w < 40.0 or h < 40.0:
            painter.end()
            return

        p = self._palette
        card = QColor(p.get("card", "#111A2E"))
        border = QColor(p.get("card_border", "#1E2B45"))
        text = QColor(p.get("text", "#E6EDF7"))
        muted = QColor(p.get("text_muted", "#9FB0C9"))
        subtle = QColor(p.get("text_subtle", "#6F819B"))
        moving = QColor(p.get("moving", "#22D3EE"))
        static = QColor(p.get("static", "#A78BFA"))
        detect = QColor(p.get("detect", "#F59E0B"))
        ok = QColor(p.get("ok", "#34D399"))

        card_path = QPainterPath()
        card_path.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), 14, 14)
        painter.fillPath(card_path, card)
        painter.save()
        painter.setClipPath(card_path)

        # 扇形几何：原点在卡片下方中央，向上张开 ±60°
        cx = w / 2.0
        cy = max(h - _BOTTOM_RESERVE, 40.0)
        sin_half = math.sin(math.radians(FOV_HALF_DEG))
        radius = min((w / 2.0 - 16.0) / sin_half, cy - _HEADER_TOP)
        if radius < 24.0:
            radius = max(12.0, min(w, h) * 0.25)

        self._draw_fan(painter, cx, cy, radius,
                       card=card, border=border, muted=muted, subtle=subtle,
                       moving=moving, static=static, ok=ok)
        self._draw_targets(painter, cx, cy, radius, w, h,
                           card=card, moving=moving, static=static, detect=detect)
        self._draw_origin(painter, cx, cy, moving=moving, card=card)
        self._draw_header(painter, w, h, text=text, subtle=subtle, ok=ok, p=p)

        painter.restore()
        painter.setPen(QPen(border, 1.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(card_path)
        painter.end()

    # ---- 扇形底图 / 距离门 / 空闲动效 ----
    def _draw_fan(self, painter: QPainter, cx: float, cy: float, radius: float, *,
                  card: QColor, border: QColor, muted: QColor, subtle: QColor,
                  moving: QColor, static: QColor, ok: QColor) -> None:
        # 扇形渐变填充
        fan = QPolygonF([
            QPointF(x, y)
            for x, y in sector_polygon(-FOV_HALF_DEG, FOV_HALF_DEG, MAX_RANGE_CM,
                                       cx, cy, radius, MAX_RANGE_CM, _ARC_STEPS * 2)
        ])
        grad = QRadialGradient(QPointF(cx, cy), max(radius, 1.0))
        grad.setColorAt(0.0, with_alpha(moving, 42))
        grad.setColorAt(0.55, with_alpha(static, 16))
        grad.setColorAt(1.0, with_alpha(moving, 7))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawPolygon(fan)

        # 0–75cm 近场盲区淡出
        r_blind = radius * MIN_RANGE_CM / MAX_RANGE_CM
        blind = QPolygonF([
            QPointF(x, y)
            for x, y in sector_polygon(-FOV_HALF_DEG, FOV_HALF_DEG, MIN_RANGE_CM,
                                       cx, cy, radius, MAX_RANGE_CM, _ARC_STEPS)
        ])
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(with_alpha(card, 165))
        painter.drawPolygon(blind)

        # 距离门弧：每 75cm 一条，共 GATE_COUNT 条（75cm..600cm）
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for gate in range(GATE_COUNT):
            r = gate_radius_px(gate, radius)
            if r <= 0.5:
                continue
            outer = gate == GATE_COUNT - 1
            blind_edge = gate == 0
            pen = QPen(with_alpha(border, 225 if outer else 132), 1.3 if outer else 1.0)
            if blind_edge:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawArc(QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r),
                            int(_QT_START_DEG * 16), int(_QT_SPAN_DEG * 16))

        # 参考线：±60° 边界、±30° 虚线、0° 中轴
        for angle, alpha, dashed, width in (
            (-FOV_HALF_DEG, 175, False, 1.2),
            (FOV_HALF_DEG, 175, False, 1.2),
            (-30.0, 92, True, 1.0),
            (30.0, 92, True, 1.0),
        ):
            ex, ey = polar_to_xy(angle, MAX_RANGE_CM, cx, cy, radius)
            pen = QPen(with_alpha(border, alpha), width)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.drawLine(QPointF(cx, cy), QPointF(ex, ey))
        ex, ey = polar_to_xy(0.0, MAX_RANGE_CM, cx, cy, radius)
        painter.setPen(QPen(with_alpha(muted, 112), 1.0))
        painter.drawLine(QPointF(cx, cy), QPointF(ex, ey))

        # 米标注 1m..6m（沿 +30° 参考线）
        meter_font = mono_font(9, QFont.DemiBold)
        if radius >= 56.0:
            for dist_m in range(1, 7):
                lx, ly = polar_to_xy(30.0, dist_m * 100.0, cx, cy, radius)
                self._draw_tag(painter, lx, ly, f"{dist_m}m", meter_font,
                               subtle, card, pad_x=3.0, pad_y=1.0)

        # 盲区标注（原点右侧）
        if radius >= 40.0:
            self._draw_tag(painter, cx + r_blind + 6.0, cy - 8.0, _BLIND_TEXT,
                           ui_font(8), subtle, card, align_center=False,
                           pad_x=3.0, pad_y=1.0)

        # 空闲轻呼吸 + 扫描线
        idle = (not self._has_sample) or self._state == STATE_NONE
        breath = 0.5 + 0.5 * math.sin(self._phase * math.pi)
        if idle:
            base = ok if self._has_sample else moving
            r_b = radius * (0.24 + 0.56 * breath)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(with_alpha(base, int(78 * (1.0 - breath * 0.62))), 1.4))
            painter.drawArc(QRectF(cx - r_b, cy - r_b, 2.0 * r_b, 2.0 * r_b),
                            int(_QT_START_DEG * 16), int(_QT_SPAN_DEG * 16))

            sweep = (self._phase / 2.0) % 1.0
            sweep_angle = -FOV_HALF_DEG + 2.0 * FOV_HALF_DEG * sweep
            trail = QPolygonF([
                QPointF(x, y)
                for x, y in sector_polygon(sweep_angle - 14.0, sweep_angle,
                                           MAX_RANGE_CM, cx, cy, radius,
                                           MAX_RANGE_CM, 8)
            ])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(with_alpha(base, 16))
            painter.drawPolygon(trail)
            sx, sy = polar_to_xy(sweep_angle, MAX_RANGE_CM, cx, cy, radius)
            painter.setPen(QPen(with_alpha(base, 118), 1.4))
            painter.drawLine(QPointF(cx, cy), QPointF(sx, sy))

    # ---- 目标距离带 ----
    def _draw_targets(self, painter: QPainter, cx: float, cy: float, radius: float,
                      w: float, h: float, *, card: QColor, moving: QColor,
                      static: QColor, detect: QColor) -> None:
        if not self._has_sample or self._state == STATE_NONE:
            return
        targets: list[tuple[int, QColor, float, str]] = []
        if self._state in (STATE_MOVING, STATE_BOTH) and self._moving_cm > 0:
            targets.append((self._moving_cm, moving, 52.0,
                            f"运动 {self._moving_cm} cm · 能量 {self._moving_energy}"))
        if self._state in (STATE_STATIC, STATE_BOTH) and self._static_cm > 0:
            targets.append((self._static_cm, static, -52.0,
                            f"静止 {self._static_cm} cm · 能量 {self._static_energy}"))
        if self._detect_cm > 0:
            targets.append((self._detect_cm, detect, 0.0,
                            f"探测 {self._detect_cm} cm"))

        # 距离带（环扇形填充 + 光晕弧 + 核心弧），不画方位点
        band_half_cm = GATE_WIDTH_CM / 2.0
        for cm, color, _angle, _label in targets:
            dist_cm = _clamp(float(cm), 0.0, MAX_RANGE_CM)
            r = radius * dist_cm / MAX_RANGE_CM
            inner_cm = max(0.0, dist_cm - band_half_cm)
            outer_cm = min(MAX_RANGE_CM, dist_cm + band_half_cm)
            outer_pts = [
                polar_to_xy(-FOV_HALF_DEG + 2.0 * FOV_HALF_DEG * i / _ARC_STEPS,
                            outer_cm, cx, cy, radius)
                for i in range(_ARC_STEPS + 1)
            ]
            inner_pts = [
                polar_to_xy(-FOV_HALF_DEG + 2.0 * FOV_HALF_DEG * i / _ARC_STEPS,
                            inner_cm, cx, cy, radius)
                for i in range(_ARC_STEPS, -1, -1)
            ]
            band = QPolygonF([QPointF(x, y) for x, y in outer_pts + inner_pts])
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(with_alpha(color, 26))
            painter.drawPolygon(band)

            if r > 0.5:
                rect = QRectF(cx - r, cy - r, 2.0 * r, 2.0 * r)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                start, span = int(_QT_START_DEG * 16), int(_QT_SPAN_DEG * 16)
                painter.setPen(QPen(with_alpha(color, 34), 14.0,
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawArc(rect, start, span)
                painter.setPen(QPen(with_alpha(color, 88), 6.0,
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawArc(rect, start, span)
                painter.setPen(QPen(with_alpha(color, 228), 2.4,
                                    Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                painter.drawArc(rect, start, span)

        # 能量/距离标注（沿不同角度错开，紧贴各自距离弧）
        for cm, color, angle, label in targets:
            lx, ly = polar_to_xy(angle, _clamp(float(cm), 0.0, MAX_RANGE_CM),
                                 cx, cy, radius)
            self._draw_target_label(painter, lx, ly, label, color, card, w, h)

    def _draw_target_label(self, painter: QPainter, wx: float, wy: float, text: str,
                           color: QColor, card: QColor, w: float, h: float) -> None:
        font = ui_font(9, QFont.DemiBold)
        fm = QFontMetrics(font)
        tw = fm.horizontalAdvance(text)
        th = fm.height()
        pad_x, pad_y = 5.0, 2.0
        half_w = tw / 2.0 + pad_x + 2.0
        low_x = 10.0 + half_w
        high_x = max(low_x, w - 10.0 - half_w)
        x = _clamp(wx, low_x, high_x)
        low_y = _HEADER_TOP + th / 2.0 + pad_y + 4.0
        high_y = max(low_y, h - _BOTTOM_RESERVE + 4.0 - th / 2.0 - pad_y)
        y = _clamp(wy, low_y, high_y)
        painter.setPen(QPen(with_alpha(color, 150), 1.0))
        painter.setBrush(with_alpha(card, 232))
        rect = QRectF(x - tw / 2.0 - pad_x, y - th / 2.0 - pad_y,
                      tw + 2.0 * pad_x, th + 2.0 * pad_y)
        painter.drawRoundedRect(rect, 5, 5)
        painter.setFont(font)
        painter.setPen(color)
        painter.drawText(QRectF(rect.left() + pad_x, rect.top() + pad_y, tw + 1.0, th),
                         Qt.AlignmentFlag.AlignCenter, text)

    # ---- 原点雷达图标 ----
    def _draw_origin(self, painter: QPainter, cx: float, cy: float,
                     *, moving: QColor, card: QColor) -> None:
        idle = (not self._has_sample) or self._state == STATE_NONE
        breath = 0.5 + 0.5 * math.sin(self._phase * math.pi)
        glow_r = 20.0 + (4.0 * breath if idle else 0.0)
        grad = QRadialGradient(QPointF(cx, cy), glow_r)
        grad.setColorAt(0.0, with_alpha(moving, 150))
        grad.setColorAt(0.55, with_alpha(moving, 46))
        grad.setColorAt(1.0, with_alpha(moving, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(grad)
        painter.drawEllipse(QPointF(cx, cy), glow_r, glow_r)

        ring_r = 9.0
        painter.setPen(QPen(with_alpha(moving, 190), 1.3))
        painter.setBrush(with_alpha(card, 242))
        painter.drawEllipse(QPointF(cx, cy), ring_r, ring_r)

        # 雷达波弧 + 中心点
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(with_alpha(moving, 220), 1.2))
        painter.drawArc(QRectF(cx - 5.6, cy - 5.6, 11.2, 11.2), 38 * 16, 104 * 16)
        painter.drawArc(QRectF(cx - 3.0, cy - 3.0, 6.0, 6.0), 46 * 16, 88 * 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(moving)
        painter.drawEllipse(QPointF(cx, cy), 1.7, 1.7)

    # ---- 标题 / 状态 / 角落标注 ----
    def _draw_header(self, painter: QPainter, w: float, h: float, *,
                     text: QColor, subtle: QColor, ok: QColor, p: dict) -> None:
        painter.setFont(ui_font(13, QFont.DemiBold))
        painter.setPen(text)
        painter.drawText(QRectF(16.0, 10.0, max(1.0, w - 100.0), 20.0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         _TITLE)

        # 右上角状态
        if not self._has_sample:
            state_text, state_col = "待机", subtle
        elif self._state == STATE_NONE:
            state_text, state_col = "无人", ok
        else:
            state_text = STATE_NAMES.get(self._state, "未知")
            state_col = QColor(state_color(p, self._state))
        chip_font = ui_font(10, QFont.DemiBold)
        fm_chip = QFontMetrics(chip_font)
        tw = fm_chip.horizontalAdvance(state_text)
        dot_r = 3.2
        gap = 5.0
        total = dot_r * 2.0 + gap + tw
        sx = w - 16.0 - total
        sy = 20.0
        if sx > 104.0:
            glow = QRadialGradient(QPointF(sx + dot_r, sy), 8.0)
            glow.setColorAt(0.0, with_alpha(state_col, 125))
            glow.setColorAt(1.0, with_alpha(state_col, 0))
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(glow)
            painter.drawEllipse(QPointF(sx + dot_r, sy), 8.0, 8.0)
            painter.setBrush(state_col)
            painter.drawEllipse(QPointF(sx + dot_r, sy), dot_r, dot_r)
            painter.setFont(chip_font)
            painter.setPen(state_col)
            painter.drawText(QRectF(sx + dot_r * 2.0 + gap, sy - 9.0, tw + 4.0, 18.0),
                             Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                             state_text)

        # 右上角规格标注
        painter.setFont(ui_font(9))
        painter.setPen(subtle)
        painter.drawText(QRectF(16.0, 30.0, max(1.0, w - 32.0), 15.0),
                         Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                         _SPEC_TEXT)

        # 底部说明标注
        painter.setFont(ui_font(9))
        painter.setPen(subtle)
        painter.drawText(QRectF(16.0, max(0.0, h - 21.0), max(1.0, w - 32.0), 14.0),
                         Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                         _FOOTNOTE)

    # ---- 小标签 ----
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
        painter.setBrush(with_alpha(bg, 228))
        painter.drawRoundedRect(QRectF(rx, ry, tw + 2.0 * pad_x, th + 2.0 * pad_y), 4, 4)
        painter.setPen(color)
        painter.drawText(QRectF(rx + pad_x, ry + pad_y, tw + 1.0, th),
                         Qt.AlignmentFlag.AlignCenter, text)
