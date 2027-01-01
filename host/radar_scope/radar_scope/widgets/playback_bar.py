"""RadarScope 工具条 + 回放条。

上排：串口端口 / 刷新 / 波特率 / 连接·断开 / 开始·停止录制 / 打开回放 /
      清空日志 / 导出截图
下排：播放·暂停 / 进度 Slider(0..1000) / 时间 mm:ss / 倍速 / 循环

仅负责交互与显示，所有数据源、录制、回放、截图逻辑都在 MainWindow 中；
通过 pyqtSignal 上报用户意图，通过 set_* 方法同步状态。
"""

from __future__ import annotations

from PyQt5.QtCore import QSize, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFont
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget
from qfluentwidgets import (
    ComboBox,
    EditableComboBox,
    FluentIcon,
    PrimaryPushButton,
    PushButton,
    SegmentedWidget,
    Slider,
    SwitchButton,
    TogglePushButton,
    ToolTipFilter,
    ToolTipPosition,
    TransparentToolButton,
)

from ..theme import PALETTES, mono_font, ui_font
from .stat_cards import PanelCard, _set_label_color

SPEED_OPTIONS: tuple[tuple[str, str, float], ...] = (
    ("0.5x", "0.5×", 0.5),
    ("1x", "1×", 1.0),
    ("2x", "2×", 2.0),
    ("4x", "4×", 4.0),
)
_SPEED_BY_ROUTE = {route: value for route, _label, value in SPEED_OPTIONS}
_ROUTE_BY_SPEED = {value: route for route, _label, value in SPEED_OPTIONS}

DEFAULT_BAUD = 256000
BAUD_OPTIONS = ("9600", "115200", "256000")
NO_PORT_TEXT = "未发现串口"
TIME_LABEL_WIDTH = 112


def format_mmss(ms) -> str:
    """毫秒 -> mm:ss（分钟可超过 59）。"""
    try:
        total_seconds = max(0, int(ms)) // 1000
    except (TypeError, ValueError):
        total_seconds = 0
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes:02d}:{seconds:02d}"


def _install_tooltip(widget: QWidget, text: str, delay: int = 400) -> None:
    widget.setToolTip(text)
    widget.installEventFilter(ToolTipFilter(widget, delay, ToolTipPosition.TOP))


class PlaybackBar(PanelCard):
    """工具条（串口/录制/回放文件/截图）+ 回放控制条。"""

    refresh_ports_requested = pyqtSignal()
    connect_requested = pyqtSignal()
    record_toggled = pyqtSignal(bool)
    open_replay_requested = pyqtSignal()
    clear_log_requested = pyqtSignal()
    export_screenshot_requested = pyqtSignal()
    play_pause_requested = pyqtSignal()
    seek_requested = pyqtSignal(float)   # 0.0 .. 1.0
    speed_changed = pyqtSignal(float)
    loop_changed = pyqtSignal(bool)

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(palette=palette, parent=parent, margins=(12, 8, 12, 8), spacing=6)
        self._palette = dict(palette or PALETTES["dark"])
        self._serial_mode = True
        self._connected = False
        self._replay_enabled = False
        self._duration_ms = 0
        self._current_ms = 0
        self._frame_count = 0
        self._speed = 1.0
        self._loop = False
        self._syncing = False
        self._user_seeking = False
        self._replay_playing = False

        self._labels: list[QLabel] = []
        self._build_toolbar()
        self._build_replay_row()

        self._seek_debounce = QTimer(self)
        self._seek_debounce.setSingleShot(True)
        self._seek_debounce.setInterval(180)
        self._seek_debounce.timeout.connect(self._on_seek_debounce)

        self._apply_palette()
        self._apply_serial_enabled()
        self._apply_replay_enabled()
        self._refresh_time_label()
        self._refresh_play_icon()

    # ------------------------------------------------------------------ UI
    def _make_label(self, text: str, mono: bool = False, weight: int = QFont.Normal,
                    size: int = 11) -> QLabel:
        label = QLabel(text, self)
        label.setFont(mono_font(size, weight) if mono else ui_font(size, weight))
        label.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self._labels.append(label)
        return label

    def _build_toolbar(self) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)

        self.port_label = self._make_label("端口")
        self.port_combo = ComboBox(self)
        self.port_combo.setFixedSize(126, 32)
        _install_tooltip(self.port_combo, "选择雷达串口（点击右侧刷新按钮重新扫描）")

        self.refresh_btn = TransparentToolButton(FluentIcon.SYNC, self)
        self.refresh_btn.setFixedSize(32, 32)
        self.refresh_btn.setIconSize(QSize(16, 16))
        _install_tooltip(self.refresh_btn, "刷新串口列表")
        self.refresh_btn.clicked.connect(self.refresh_ports_requested.emit)

        self.baud_label = self._make_label("波特率")
        self.baud_combo = EditableComboBox(self)
        self.baud_combo.addItems(list(BAUD_OPTIONS))
        self.baud_combo.setCurrentText(str(DEFAULT_BAUD))
        self.baud_combo.setFixedSize(104, 32)
        _install_tooltip(self.baud_combo, "串口波特率（radar_bridge/LD2410C 原始帧 256000；rx_receiver 日志 115200）")

        self.connect_btn = PrimaryPushButton("连接", self, FluentIcon.CONNECT)
        self.connect_btn.setFixedSize(98, 32)
        self.connect_btn.setIconSize(QSize(14, 14))
        _install_tooltip(self.connect_btn, "连接 / 断开串口")
        self.connect_btn.clicked.connect(self.connect_requested.emit)

        self.record_btn = TogglePushButton("开始录制", self)
        self.record_btn.setFixedSize(106, 32)
        self.record_btn.setChecked(False)
        _install_tooltip(self.record_btn, "录制任意来源的 Sample 到 CSV（开始录制 / 停止录制）")
        self.record_btn.clicked.connect(self._on_record_clicked)

        self.open_replay_btn = PushButton("打开回放", self, FluentIcon.FOLDER)
        self.open_replay_btn.setFixedSize(108, 32)
        self.open_replay_btn.setIconSize(QSize(14, 14))
        _install_tooltip(self.open_replay_btn, "打开回放文件 (*.csv *.txt *.log)")
        self.open_replay_btn.clicked.connect(self.open_replay_requested.emit)

        self.clear_btn = PushButton("清空日志", self, FluentIcon.BROOM)
        self.clear_btn.setFixedSize(104, 32)
        self.clear_btn.setIconSize(QSize(14, 14))
        _install_tooltip(self.clear_btn, "清空距离/能量曲线、雷达视图与原始帧日志")
        self.clear_btn.clicked.connect(self.clear_log_requested.emit)

        self.screenshot_btn = PushButton("导出截图", self, FluentIcon.CAMERA)
        self.screenshot_btn.setFixedSize(104, 32)
        self.screenshot_btn.setIconSize(QSize(14, 14))
        _install_tooltip(self.screenshot_btn, "保存当前界面截图到 recordings/screenshots")
        self.screenshot_btn.clicked.connect(self.export_screenshot_requested.emit)

        row.addWidget(self.port_label)
        row.addWidget(self.port_combo)
        row.addWidget(self.refresh_btn)
        row.addSpacing(4)
        row.addWidget(self.baud_label)
        row.addWidget(self.baud_combo)
        row.addSpacing(4)
        row.addWidget(self.connect_btn)
        row.addWidget(self.record_btn)
        row.addStretch(1)
        row.addWidget(self.open_replay_btn)
        row.addWidget(self.clear_btn)
        row.addWidget(self.screenshot_btn)
        self._layout.addLayout(row)

    def _build_replay_row(self) -> None:
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.replay_label = self._make_label("回放控制")
        self.replay_label.setMinimumWidth(52)

        self.play_btn = PrimaryPushButton("", self, FluentIcon.PLAY)
        self.play_btn.setFixedSize(44, 32)
        self.play_btn.setIconSize(QSize(14, 14))
        _install_tooltip(self.play_btn, "播放 / 暂停回放")
        self.play_btn.clicked.connect(self.play_pause_requested.emit)

        self.slider = Slider(Qt.Orientation.Horizontal, self)
        self.slider.setRange(0, 1000)
        self.slider.setValue(0)
        self.slider.setFixedHeight(24)
        self.slider.setMinimumWidth(160)
        self.slider.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        _install_tooltip(self.slider, "拖动或点击定位回放进度")
        self.slider.sliderPressed.connect(self._on_slider_pressed)
        self.slider.sliderMoved.connect(self._on_slider_moved)
        self.slider.sliderReleased.connect(self._on_slider_released)
        self.slider.clicked.connect(self._on_slider_clicked)

        self.time_label = self._make_label("00:00 / 00:00", mono=True, weight=QFont.DemiBold, size=11)
        self.time_label.setFixedWidth(TIME_LABEL_WIDTH)
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        _install_tooltip(self.time_label, "当前回放时间 / 总时长（mm:ss）")

        self.speed_selector = SegmentedWidget(self)
        for route, label, _value in SPEED_OPTIONS:
            self.speed_selector.addItem(route, label)
        self.speed_selector.setItemFontSize(11)
        self.speed_selector.setFixedSize(184, 30)
        _install_tooltip(self.speed_selector, "回放倍速（0.5× / 1× / 2× / 4×）")
        self.speed_selector.setCurrentItem("1x")
        self.speed_selector.currentItemChanged.connect(self._on_speed_route_changed)

        self.loop_label = self._make_label("循环")
        self.loop_switch = SwitchButton(self)
        self.loop_switch.setOnText("开")
        self.loop_switch.setOffText("关")
        self.loop_switch.setChecked(False)
        _install_tooltip(self.loop_switch, "回放结束后从头循环播放")
        self.loop_switch.checkedChanged.connect(self._on_loop_changed)

        row.addWidget(self.replay_label)
        row.addWidget(self.play_btn)
        row.addSpacing(2)
        row.addWidget(self.slider, 1)
        row.addWidget(self.time_label)
        row.addSpacing(4)
        row.addWidget(self.speed_selector)
        row.addSpacing(4)
        row.addWidget(self.loop_label)
        row.addWidget(self.loop_switch)
        self._layout.addLayout(row)

    # -------------------------------------------------------------- 主题
    def _on_palette_changed(self) -> None:
        self._apply_palette()

    def _apply_palette(self) -> None:
        p = self._palette
        for label in self._labels:
            _set_label_color(label, p["text_muted"])
        _set_label_color(self.time_label, p["text"])
        self.slider.setThemeColor(p["accent"], p["accent"])
        self.slider.update()

    # ---------------------------------------------------------- 串口控件
    def set_ports(self, ports) -> tuple[bool, str | None]:
        """填充端口列表；保留原选择。返回 (是否发现串口, 当前选中端口)。"""
        previous = self.selected_port()
        port_list = [(str(dev), str(desc)) for dev, desc in (ports or [])]
        self.port_combo.clear()
        if port_list:
            for device, _desc in port_list:
                self.port_combo.addItem(device, userData=device)
            target = previous if any(d == previous for d, _ in port_list) else port_list[0][0]
            index = self.port_combo.findData(target)
            if index >= 0:
                self.port_combo.setCurrentIndex(index)
            tip = "可用串口：\n" + "\n".join(
                f"{device} — {desc}" if desc else device for device, desc in port_list
            )
            _install_tooltip(self.port_combo, tip)
            return True, self.selected_port()
        self.port_combo.addItem(NO_PORT_TEXT, userData=None)
        self.port_combo.setCurrentIndex(0)
        _install_tooltip(self.port_combo, "未发现可用串口，请检查 USB 连接后点击刷新")
        return False, None

    def selected_port(self) -> str | None:
        data = self.port_combo.currentData()
        if data is None:
            return None
        text = str(data).strip()
        if not text or text == NO_PORT_TEXT:
            return None
        return text

    def selected_baud(self) -> int:
        text = (self.baud_combo.currentText() or "").strip()
        try:
            baud = int(text)
        except (TypeError, ValueError):
            return DEFAULT_BAUD
        return baud if baud > 0 else DEFAULT_BAUD

    def set_serial_mode(self, enabled: bool) -> None:
        self._serial_mode = bool(enabled)
        self._apply_serial_enabled()

    def set_serial_enabled(self, enabled: bool) -> None:
        self.set_serial_mode(enabled)

    def set_connected(self, connected: bool) -> None:
        self._connected = bool(connected)
        self.connect_btn.setText("断开" if self._connected else "连接")
        self._apply_serial_enabled()

    def is_connected(self) -> bool:
        return self._connected

    def _apply_serial_enabled(self) -> None:
        editable = self._serial_mode and not self._connected
        self.port_combo.setEnabled(editable)
        self.refresh_btn.setEnabled(editable)
        self.baud_combo.setEnabled(editable)
        self.connect_btn.setEnabled(self._serial_mode)

    # ---------------------------------------------------------- 录制按钮
    def _on_record_clicked(self, _checked: bool = False) -> None:
        # 以控件最终选中状态为准；MainWindow 会调用 set_recording 修正/同步
        self.record_toggled.emit(self.record_btn.isChecked())

    def set_recording(self, active: bool) -> None:
        active = bool(active)
        self.record_btn.blockSignals(True)
        self.record_btn.setChecked(active)
        self.record_btn.blockSignals(False)
        self.record_btn.setText("停止录制" if active else "开始录制")

    def is_recording(self) -> bool:
        return self.record_btn.isChecked()

    # ---------------------------------------------------------- 回放状态
    def set_replay_enabled(self, enabled: bool) -> None:
        self._replay_enabled = bool(enabled)
        self._apply_replay_enabled()

    def _apply_replay_enabled(self) -> None:
        on = self._replay_enabled
        self.play_btn.setEnabled(on)
        self.slider.setEnabled(on)
        self.speed_selector.setEnabled(on)
        self.loop_switch.setEnabled(on)

    def _refresh_play_icon(self) -> None:
        icon = FluentIcon.PAUSE if self._replay_playing else FluentIcon.PLAY
        self.play_btn.setIcon(icon)
        self.play_btn.setToolTip("暂停回放" if self._replay_playing else "播放回放")

    def set_playback_playing(self, playing: bool) -> None:
        self._replay_playing = bool(playing)
        self._refresh_play_icon()

    def is_playback_playing(self) -> bool:
        return self._replay_playing

    def set_duration(self, duration_ms: int, frame_count: int | None = None) -> None:
        try:
            duration = max(0, int(duration_ms))
        except (TypeError, ValueError):
            duration = 0
        self._duration_ms = duration
        if frame_count is not None:
            self._frame_count = max(0, int(frame_count))
        if self._current_ms > duration:
            self._current_ms = duration
        if not self._user_seeking:
            self._sync_slider(self._current_ms)
        self._refresh_time_label()

    def set_progress(self, current_ms: int) -> None:
        try:
            current = max(0, int(current_ms))
        except (TypeError, ValueError):
            current = 0
        if self._duration_ms > 0:
            current = min(current, self._duration_ms)
        # 用户正在拖动时不回写滑块，避免进度信号回环造成跳动
        if self._user_seeking:
            return
        self._current_ms = current
        self._sync_slider(current)
        self._refresh_time_label()

    def _sync_slider(self, current_ms: int) -> None:
        if self._duration_ms > 0:
            value = int(round(current_ms / self._duration_ms * 1000.0))
        else:
            value = 0
        value = max(0, min(1000, value))
        if value == self.slider.value():
            return
        self._syncing = True
        try:
            self.slider.setValue(value)
        finally:
            self._syncing = False

    def _refresh_time_label(self) -> None:
        current = min(self._current_ms, self._duration_ms) if self._duration_ms > 0 else 0
        self.time_label.setText(f"{format_mmss(current)} / {format_mmss(self._duration_ms)}")
        if self._duration_ms > 0:
            tip = f"当前 {format_mmss(current)} / 总时长 {format_mmss(self._duration_ms)}"
            if self._frame_count:
                tip += f" · {self._frame_count:,} 帧"
        else:
            tip = "当前回放时间 / 总时长（mm:ss）"
        self.time_label.setToolTip(tip)

    def reset_replay(self) -> None:
        self._duration_ms = 0
        self._current_ms = 0
        self._frame_count = 0
        self._user_seeking = False
        self._seek_debounce.stop()
        self._syncing = True
        try:
            self.slider.setValue(0)
        finally:
            self._syncing = False
        self._refresh_time_label()

    def clear_replay(self) -> None:
        self.reset_replay()
        self.set_playback_playing(False)

    # ---------------------------------------------------------- 滑块交互
    def _on_slider_pressed(self) -> None:
        self._user_seeking = True
        self._seek_debounce.stop()

    def _on_slider_moved(self, value: int) -> None:
        if self._syncing or not self.slider.isEnabled():
            return
        # 槽内拖拽没有 sliderReleased，拖动期间先屏蔽进度回写，停止移动后再真正 seek
        self._user_seeking = True
        self._preview_seek(value)
        self._seek_debounce.start()

    def _on_seek_debounce(self) -> None:
        self._user_seeking = False
        self._emit_seek()

    def _on_slider_released(self) -> None:
        self._user_seeking = False
        self._seek_debounce.stop()
        if self._syncing or not self.slider.isEnabled():
            return
        self._emit_seek()

    def _on_slider_clicked(self, value: int) -> None:
        if self._syncing or not self.slider.isEnabled():
            return
        self._user_seeking = False
        self._seek_debounce.stop()
        self._preview_seek(value)
        self._emit_seek()

    def _preview_seek(self, value: int) -> None:
        if self._duration_ms > 0:
            self._current_ms = int(round(max(0, min(1000, value)) / 1000.0 * self._duration_ms))
        else:
            self._current_ms = 0
        self._refresh_time_label()

    def _emit_seek(self) -> None:
        if not self.slider.isEnabled():
            return
        frac = max(0.0, min(1.0, self.slider.value() / 1000.0))
        self.seek_requested.emit(frac)

    # ---------------------------------------------------------- 倍速/循环
    def _on_speed_route_changed(self, route: str) -> None:
        speed = _SPEED_BY_ROUTE.get(route, 1.0)
        if abs(speed - self._speed) < 1e-9:
            return
        self._speed = speed
        self.speed_changed.emit(speed)

    def speed(self) -> float:
        return self._speed

    def set_speed(self, speed: float) -> None:
        try:
            value = float(speed)
        except (TypeError, ValueError):
            value = 1.0
        if value <= 0:
            value = 1.0
        # 非预设倍速时选最接近的档位显示
        nearest = min(_SPEED_BY_ROUTE.values(), key=lambda v: abs(v - value))
        route = _ROUTE_BY_SPEED[nearest]
        self._speed = value
        if self.speed_selector.currentRouteKey() != route:
            self.speed_selector.setCurrentItem(route)

    def _on_loop_changed(self, checked: bool) -> None:
        self._loop = bool(checked)
        self.loop_changed.emit(self._loop)

    def set_loop(self, enabled: bool) -> None:
        enabled = bool(enabled)
        self._loop = enabled
        self.loop_switch.blockSignals(True)
        self.loop_switch.setChecked(enabled)
        self.loop_switch.blockSignals(False)
