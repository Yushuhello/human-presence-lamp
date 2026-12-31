"""RadarScope 底部原始帧日志表与帧详情对话框。"""

from __future__ import annotations

import re
from collections import deque
from datetime import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor, QFont
from PyQt5.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import PrimaryPushButton, SwitchButton, TableWidget, setCustomStyleSheet

from ..models import STATE_EN_NAMES, STATE_NAMES
from ..theme import PALETTES, mono_font, state_color, ui_font, with_alpha
from .stat_cards import PanelCard, format_clock

MAX_TABLE_ROWS = 500
COLUMN_HEADERS = [
    "时间 (HH:MM:SS.mmm)",
    "状态",
    "运动距离 / 能量",
    "静止距离 / 能量",
    "探测距离",
    "原始帧 (hex)",
]
COLUMN_WIDTHS = [154, 86, 134, 134, 90]


def format_full_time(epoch_ms: int) -> str:
    try:
        ts = int(epoch_ms)
    except (TypeError, ValueError):
        return "—"
    if ts <= 0:
        return "—"
    dt = datetime.fromtimestamp(ts / 1000.0)
    return dt.strftime("%Y-%m-%d %H:%M:%S.") + f"{ts % 1000:03d}"


def pretty_hex(raw: str) -> str:
    """把原始 hex 按字节空格分隔，非 hex 文本原样返回。"""
    text = str(raw or "").strip()
    if not text:
        return "—"
    compact = re.sub(r"\s+", "", text)
    if len(compact) % 2 == 0 and all(c in "0123456789abcdefABCDEF" for c in compact):
        return " ".join(compact[i:i + 2] for i in range(0, len(compact), 2))
    return text


def _table_qss(p: dict) -> str:
    selection = QColor(p["selection"])
    sel_rgba = f"rgba({selection.red()}, {selection.green()}, {selection.blue()}, {selection.alpha()})"
    return f"""
QTableWidget {{
    background-color: transparent;
    alternate-background-color: transparent;
    border: none;
    outline: none;
    color: {p['text']};
    gridline-color: {p['border']};
    selection-background-color: {p['selection']};
    selection-color: {p['text']};
}}
QTableWidget::item {{
    background-color: transparent;
    border: none;
    padding: 2px 8px;
}}
QTableWidget::item:selected {{
    background-color: {sel_rgba};
}}
QHeaderView {{
    background-color: transparent;
    border: none;
}}
QHeaderView::section {{
    background-color: {p['card_alt']};
    color: {p['text_muted']};
    border: none;
    border-bottom: 1px solid {p['border']};
    padding: 4px 8px;
    font-weight: 600;
}}
QTableCornerButton::section {{
    background-color: transparent;
    border: none;
}}
"""


class FrameDetailDialog(QDialog):
    """帧详情：解码字段 + 等宽 hex + 完整时间。"""

    def __init__(self, sample, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette or PALETTES["dark"])
        self._sample = sample
        p = self._palette
        self.setWindowTitle("帧详情 · RadarScope")
        self.setModal(True)
        self.setMinimumWidth(480)
        self.setStyleSheet(f"QDialog {{ background: {p['bg']}; }}")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 16, 18, 14)
        layout.setSpacing(10)

        title = QLabel("帧详情", self)
        title.setStyleSheet(f"color: {p['text']}; background: transparent;")
        title.setFont(ui_font(15, QFont.DemiBold))
        layout.addWidget(title)

        ts = int(getattr(sample, "timestamp_ms", 0) or 0)
        time_label = QLabel(format_full_time(ts), self)
        time_label.setStyleSheet(f"color: {p['text_muted']}; background: transparent;")
        time_label.setFont(mono_font(12))
        time_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(time_label)

        state = int(getattr(sample, "state", 0) or 0)
        state_name = STATE_NAMES.get(state, "未知")
        state_en = STATE_EN_NAMES.get(state, str(state))
        moving_cm = int(getattr(sample, "moving_cm", 0) or 0)
        moving_energy = int(getattr(sample, "moving_energy", 0) or 0)
        static_cm = int(getattr(sample, "static_cm", 0) or 0)
        static_energy = int(getattr(sample, "static_energy", 0) or 0)
        detect_cm = int(getattr(sample, "detect_cm", 0) or 0)

        grid = QGridLayout()
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(6)
        fields = [
            ("状态", f"{state_name}  ({state_en})", state_color(p, state)),
            ("运动距离", f"{moving_cm} cm", None),
            ("运动能量", f"{moving_energy} / 100", None),
            ("静止距离", f"{static_cm} cm", None),
            ("静止能量", f"{static_energy} / 100", None),
            ("探测距离", f"{detect_cm} cm", None),
        ]
        for idx, (name, value, color) in enumerate(fields):
            row, col = divmod(idx, 2)
            name_label = QLabel(name, self)
            name_label.setFont(ui_font(11))
            name_label.setStyleSheet(f"color: {p['text_subtle']}; background: transparent;")
            value_label = QLabel(value, self)
            value_label.setFont(mono_font(12, QFont.DemiBold))
            value_label.setStyleSheet(
                f"color: {color or p['text']}; background: transparent;"
            )
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            cell = QVBoxLayout()
            cell.setContentsMargins(0, 0, 0, 0)
            cell.setSpacing(0)
            cell.addWidget(name_label)
            cell.addWidget(value_label)
            grid.addLayout(cell, row, col)
        layout.addLayout(grid)

        divider = QFrame(self)
        divider.setFixedHeight(1)
        divider.setStyleSheet(f"background: {p['border']}; border: none;")
        layout.addWidget(divider)

        hex_title = QLabel("原始帧 HEX", self)
        hex_title.setFont(ui_font(11, QFont.DemiBold))
        hex_title.setStyleSheet(f"color: {p['text_muted']}; background: transparent;")
        layout.addWidget(hex_title)

        self.hex_view = QPlainTextEdit(self)
        self.hex_view.setReadOnly(True)
        self.hex_view.setFont(mono_font(12))
        self.hex_view.setPlainText(pretty_hex(getattr(sample, "raw_hex", "")))
        self.hex_view.setMinimumHeight(64)
        self.hex_view.setMaximumHeight(118)
        self.hex_view.setLineWrapMode(QPlainTextEdit.WidgetWidth)
        self.hex_view.setStyleSheet(
            f"QPlainTextEdit {{ background: {p['card']}; color: {p['text']};"
            f" border: 1px solid {p['border']}; border-radius: 8px; padding: 8px;"
            f" selection-background-color: {p['selection']}; }}"
        )
        layout.addWidget(self.hex_view)

        footer = QHBoxLayout()
        footer.setContentsMargins(0, 2, 0, 0)
        footer.addStretch(1)
        self.close_button = PrimaryPushButton("关闭", self)
        self.close_button.setFixedWidth(88)
        self.close_button.clicked.connect(self.accept)
        footer.addWidget(self.close_button)
        layout.addLayout(footer)


class FrameTable(PanelCard):
    """原始帧日志表：保留最近 500 行，等宽字体，自动滚动，点击查看详情。"""

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(palette=palette, parent=parent, margins=(14, 8, 14, 10), spacing=6)
        self._palette = dict(palette or PALETTES["dark"])
        self._rows: deque = deque(maxlen=MAX_TABLE_ROWS)
        self._auto_scroll = True
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumHeight(96)

        # ---- 头部 ----
        self.title_label = QLabel("原始帧日志", self)
        self.title_label.setFont(ui_font(13, QFont.DemiBold))
        self.count_label = QLabel(f"0 / {MAX_TABLE_ROWS}", self)
        self.count_label.setFont(mono_font(10))
        self.auto_label = QLabel("自动滚动", self)
        self.auto_label.setFont(ui_font(11))
        self.auto_switch = SwitchButton(self)
        self.auto_switch.setOnText("开")
        self.auto_switch.setOffText("关")
        self.auto_switch.setChecked(True)
        self.auto_switch.setToolTip("最新帧到达时自动滚动到底部")
        self.auto_switch.checkedChanged.connect(self._on_auto_scroll_changed)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(8)
        header.addWidget(self.title_label)
        header.addWidget(self.count_label)
        header.addStretch(1)
        header.addWidget(self.auto_label)
        header.addWidget(self.auto_switch)
        self._layout.addLayout(header)

        # ---- 表格 ----
        self.table = TableWidget(self)
        self.table.setColumnCount(len(COLUMN_HEADERS))
        self.table.setHorizontalHeaderLabels(COLUMN_HEADERS)
        self.table.setBorderVisible(False)
        self.table.setBorderRadius(0)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.setSortingEnabled(False)
        self.table.setAlternatingRowColors(False)
        self.table.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.table.setFont(mono_font(11))
        self.table.setMinimumHeight(60)
        v_header = self.table.verticalHeader()
        if v_header is not None:
            v_header.setVisible(False)
            v_header.setDefaultSectionSize(28)
        h_header = self.table.horizontalHeader()
        if h_header is not None:
            h_header.setFixedHeight(30)
            h_header.setHighlightSections(False)
            h_header.setDefaultAlignment(
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
            )
            h_header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        for col, width in enumerate(COLUMN_WIDTHS):
            self.table.setColumnWidth(col, width)
        if h_header is not None:
            h_header.setSectionResizeMode(len(COLUMN_HEADERS) - 1, QHeaderView.ResizeMode.Stretch)
        self.table.cellClicked.connect(self._on_cell_activated)
        self.table.cellDoubleClicked.connect(self._on_cell_activated)
        setCustomStyleSheet(self.table, _table_qss(PALETTES["light"]), _table_qss(PALETTES["dark"]))
        self._layout.addWidget(self.table, 1)

        self._apply_palette()

    # ---- 主题 ----
    def _on_palette_changed(self) -> None:
        self._apply_palette()
        self._refresh_row_colors()

    def _apply_palette(self) -> None:
        p = self._palette
        self.title_label.setStyleSheet(f"color: {p['text']}; background: transparent;")
        self.count_label.setStyleSheet(f"color: {p['text_subtle']}; background: transparent;")
        self.auto_label.setStyleSheet(f"color: {p['text_muted']}; background: transparent;")

    def _refresh_row_colors(self) -> None:
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 1)
            if item is not None and row < len(self._rows):
                state = int(getattr(self._rows[row], "state", 0) or 0)
                item.setForeground(QColor(state_color(self._palette, state)))

    # ---- 数据 ----
    def add_sample(self, sample) -> None:
        ts = int(getattr(sample, "timestamp_ms", 0) or 0)
        state = int(getattr(sample, "state", 0) or 0)
        raw = str(getattr(sample, "raw_hex", "") or "")
        row_values = [
            format_clock(ts),
            STATE_NAMES.get(state, str(state)),
            f"{int(getattr(sample, 'moving_cm', 0) or 0)} cm / {int(getattr(sample, 'moving_energy', 0) or 0)}",
            f"{int(getattr(sample, 'static_cm', 0) or 0)} cm / {int(getattr(sample, 'static_energy', 0) or 0)}",
            f"{int(getattr(sample, 'detect_cm', 0) or 0)} cm",
            raw or "—",
        ]
        if self.table.rowCount() >= MAX_TABLE_ROWS:
            self.table.removeRow(0)
        self._rows.append(sample)
        row = self.table.rowCount()
        self.table.insertRow(row)
        state_color_value = QColor(state_color(self._palette, state))
        for col, text in enumerate(row_values):
            item = QTableWidgetItem(text)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            if col == 1:
                item.setForeground(state_color_value)
            if col == len(row_values) - 1:
                item.setToolTip(text)
            self.table.setItem(row, col, item)
        self.count_label.setText(f"{self.table.rowCount()} / {MAX_TABLE_ROWS}")
        if self._auto_scroll and self.auto_switch.isChecked():
            self.table.scrollToBottom()

    def clear(self) -> None:
        self.table.setRowCount(0)
        self._rows.clear()
        self.count_label.setText(f"0 / {MAX_TABLE_ROWS}")

    def row_count(self) -> int:
        return self.table.rowCount()

    def sample_at(self, row: int):
        if 0 <= row < len(self._rows):
            return self._rows[row]
        return None

    # ---- 交互 ----
    def _on_auto_scroll_changed(self, checked: bool) -> None:
        self._auto_scroll = bool(checked)
        if self._auto_scroll:
            self.table.scrollToBottom()

    def _on_cell_activated(self, row: int, _column: int) -> None:
        # 单击已弹出模态对话框；双击事件在对话框关闭后可能到达，这里做去重保护。
        if getattr(self, "_detail_open", False):
            return
        sample = self.sample_at(row)
        if sample is None:
            return
        self._detail_open = True
        try:
            dialog = FrameDetailDialog(sample, self._palette, self)
            dialog.exec_()
        finally:
            self._detail_open = False

    def show_detail_for_row(self, row: int) -> bool:
        sample = self.sample_at(row)
        if sample is None:
            return False
        dialog = FrameDetailDialog(sample, self._palette, self)
        dialog.exec_()
        return True
