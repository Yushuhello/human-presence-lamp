"""RadarScope 滚动曲线面板（pyqtgraph）。

ChartsPanel 用于距离曲线（0-600cm）与能量曲线（0-100）；X 轴为滚动时间窗
（30s / 60s / 5min，最新样本在右侧），使用 numpy + deque + setData 避免重建。
"""

from __future__ import annotations

from collections import deque

import numpy as np
import pyqtgraph as pg
from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget
from qfluentwidgets import SegmentedWidget

from ..theme import PALETTES, ui_font, with_alpha
from .stat_cards import PanelCard

WINDOW_OPTIONS: tuple[tuple[str, int], ...] = (
    ("30s", 30),
    ("60s", 60),
    ("5min", 300),
)
WINDOW_SECONDS = dict(WINDOW_OPTIONS)
MAX_SAMPLES = 7200  # 10Hz × 5min 窗口 + 余量


class ChartsPanel(PanelCard):
    """带滚动时间窗的实时刻线图卡片。"""

    def __init__(self, title: str, series: list[dict], y_min: float, y_max: float,
                 unit: str = "", window_seconds: int = 60,
                 palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(palette=palette, parent=parent, margins=(14, 10, 14, 10), spacing=6)
        self._palette = dict(palette or PALETTES["dark"])
        self._y_min = float(y_min)
        self._y_max = float(y_max)
        self._unit = unit
        self._window_s = 60
        for key, seconds in WINDOW_OPTIONS:
            if seconds == int(window_seconds):
                self._window_s = int(seconds)
                break
        self._paused = False
        self._ts_ms: deque[int] = deque(maxlen=MAX_SAMPLES)
        self._specs: list[dict] = [dict(item) for item in series]
        self._values: dict[str, deque[float]] = {
            spec["attr"]: deque(maxlen=MAX_SAMPLES) for spec in self._specs
        }
        self.curves: dict[str, pg.PlotDataItem] = {}
        self._legend_labels: dict[str, QLabel] = {}

        # ---- 头部：标题 + 图例 + 时间窗切换 ----
        self.title_label = QLabel(title, self)
        self.title_label.setFont(ui_font(13, QFont.DemiBold))
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(10)
        header.addWidget(self.title_label)
        for spec in self._specs:
            chip = QLabel(f"● {spec['label']}", self)
            chip.setFont(ui_font(11))
            chip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            self._legend_labels[spec["attr"]] = chip
            header.addWidget(chip)
        header.addStretch(1)
        self.window_selector = SegmentedWidget(self)
        self.window_selector.setItemFontSize(11)
        self.window_selector.setFixedHeight(30)
        for route, seconds in WINDOW_OPTIONS:
            self.window_selector.addItem(route, route)
        self.window_selector.setCurrentItem(self._window_route())
        self.window_selector.currentItemChanged.connect(self._on_window_changed)
        header.addWidget(self.window_selector)
        self._layout.addLayout(header)

        # ---- 图形本体（透明背景，卡片底色透出）----
        self.plot_widget = pg.PlotWidget(self)
        self.plot_widget.setBackground(None)
        self.plot_widget.setStyleSheet("background: transparent; border: none;")
        self.plot_widget.setMinimumHeight(108)
        self.plot_widget.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.plot_widget.setMenuEnabled(False)
        self.plot_widget.hideButtons()
        plot_item = self.plot_widget.getPlotItem()
        if plot_item is None:
            raise RuntimeError("pyqtgraph PlotWidget 未提供 PlotItem")
        view_box = plot_item.getViewBox()
        if view_box is None:
            raise RuntimeError("pyqtgraph PlotItem 未提供 ViewBox")
        self.plot_item = plot_item
        self.view_box = view_box
        self.view_box.setMouseEnabled(False, False)
        self.view_box.setDefaultPadding(0.0)
        self.view_box.disableAutoRange()
        self.plot_item.hideButtons()
        self.plot_item.setMenuEnabled(False)
        self.plot_item.showGrid(x=True, y=True, alpha=0.22)
        self.plot_item.setYRange(self._y_min, self._y_max, padding=0.0)
        self.plot_item.setXRange(0.0, float(self._window_s), padding=0.0)
        self._layout.addWidget(self.plot_widget, 1)

        self._bottom_axis = self.plot_item.getAxis("bottom")
        self._left_axis = self.plot_item.getAxis("left")
        for axis in (self._bottom_axis, self._left_axis):
            axis.setStyle(tickFont=ui_font(9), tickTextOffset=3)

        for spec in self._specs:
            attr = spec["attr"]
            color = QColor(self._palette[spec.get("color_key", "accent")])
            pen = pg.mkPen(color, width=2.0)
            if spec.get("fill"):
                curve = self.plot_item.plot(
                    pen=pen,
                    fillLevel=0.0,
                    brush=pg.mkBrush(with_alpha(color, 58)),
                )
            else:
                curve = self.plot_item.plot(pen=pen)
            curve.setClipToView(True)
            curve.setDownsampling(auto=True, method="peak")
            self.curves[attr] = curve

        self._apply_palette()

    # ---- 主题 ----
    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        super().set_palette(self._palette)
        self._apply_palette()

    def _apply_palette(self) -> None:
        p = self._palette
        muted = QColor(p["text_muted"])
        subtle = QColor(p["text_subtle"])
        grid_color = QColor(p["grid"])
        self.title_label.setStyleSheet(f"color: {p['text']}; background: transparent;")
        for axis in (self._bottom_axis, self._left_axis):
            axis.setPen(pg.mkPen(with_alpha(grid_color, 130), width=1))
            axis.setTextPen(pg.mkPen(subtle))
        self._bottom_axis.setLabel("时间窗口 (s) · 最新在右", color=subtle.name(), size="9pt")
        self._left_axis.setLabel(self._unit, color=subtle.name(), size="9pt")
        alpha = 0.20 if self._is_dark(p) else 0.32
        self.plot_item.showGrid(x=True, y=True, alpha=alpha)
        self.plot_item.setYRange(self._y_min, self._y_max, padding=0.0)
        for spec in self._specs:
            attr = spec["attr"]
            color = QColor(p[spec.get("color_key", "accent")])
            curve = self.curves.get(attr)
            if curve is not None:
                curve.setPen(pg.mkPen(color, width=2.0))
                if spec.get("fill"):
                    curve.setBrush(pg.mkBrush(with_alpha(color, 64 if self._is_dark(p) else 46)))
            chip = self._legend_labels.get(attr)
            if chip is not None:
                chip.setStyleSheet(f"color: {color.name()}; background: transparent;")

    @staticmethod
    def _is_dark(palette: dict) -> bool:
        return QColor(palette["bg"]).lightness() < 128

    # ---- 时间窗 ----
    def _window_route(self) -> str:
        for route, seconds in WINDOW_OPTIONS:
            if seconds == self._window_s:
                return route
        return "60s"

    def window_seconds(self) -> int:
        return self._window_s

    def _on_window_changed(self, route: str) -> None:
        seconds = WINDOW_SECONDS.get(route)
        if seconds is None or seconds == self._window_s:
            return
        self._window_s = int(seconds)
        self.plot_item.setXRange(0.0, float(self._window_s), padding=0.0)
        self._redraw_latest()

    def set_window_seconds(self, seconds: int) -> None:
        if seconds not in WINDOW_SECONDS.values():
            return
        self._window_s = int(seconds)
        route = self._window_route()
        if self.window_selector.currentRouteKey() != route:
            self.window_selector.setCurrentItem(route)  # 触发 _on_window_changed
        else:
            self.plot_item.setXRange(0.0, float(self._window_s), padding=0.0)
            self._redraw_latest()

    # ---- 数据 ----
    def add_sample(self, sample) -> None:
        try:
            ts = int(getattr(sample, "timestamp_ms", 0) or 0)
        except (TypeError, ValueError):
            ts = 0
        self._ts_ms.append(ts)
        for spec in self._specs:
            attr = spec["attr"]
            try:
                value = float(getattr(sample, attr, 0.0) or 0.0)
            except (TypeError, ValueError):
                value = 0.0
            self._values[attr].append(value)
        if not self._paused:
            self._redraw_latest()

    def _redraw_latest(self) -> None:
        n = len(self._ts_ms)
        if n == 0:
            for curve in self.curves.values():
                curve.setData([], [])
            return
        ts_arr = np.fromiter(self._ts_ms, dtype=np.float64, count=n)
        newest = ts_arr[-1]
        window = float(self._window_s)
        cutoff = newest - window * 1000.0
        mask = ts_arr >= cutoff
        x = (ts_arr[mask] - newest) / 1000.0 + window
        np.clip(x, 0.0, window, out=x)
        for spec in self._specs:
            attr = spec["attr"]
            curve = self.curves.get(attr)
            if curve is None:
                continue
            values = np.fromiter(self._values[attr], dtype=np.float64, count=n)
            curve.setData(x, values[mask])

    def clear(self) -> None:
        self._ts_ms.clear()
        for values in self._values.values():
            values.clear()
        for curve in self.curves.values():
            curve.setData([], [])
        self.plot_item.setXRange(0.0, float(self._window_s), padding=0.0)

    def set_paused(self, paused: bool) -> None:
        paused = bool(paused)
        if paused == self._paused:
            return
        self._paused = paused
        if not self._paused:
            self._redraw_latest()

    def is_paused(self) -> bool:
        return self._paused
