"""RadarScope 主窗口：单页仪表盘 + 数据源/录制/回放/主题编排。"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import (
    QBrush,
    QColor,
    QFont,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
)
from PyQt5.QtWidgets import (
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    FluentIcon,
    InfoBar,
    SegmentedWidget,
    SwitchButton,
    ToolTipFilter,
    ToolTipPosition,
    TransparentToolButton,
)

from .filters import SampleFilter
from .recorder import Recorder
from .sources import DemoSource, ReplaySource, SerialSource, available_ports
from .theme import (
    ThemeManager,
    get_theme_manager,
    mono_font,
    set_theme_manager,
    ui_font,
)
from .widgets import (
    ChartsPanel,
    FrameTable,
    HealthCard,
    KpiRow,
    PlaybackBar,
    ProximityView,
    StatusPill,
    format_mmss,
)
from .widgets.range_space_view import RangeSpaceView
from .widgets.stat_cards import PanelCard, _set_label_color

APP_TITLE = "RadarScope · LD2410C 雷达上位机"
APP_SUBTITLE = "LD2410C 24GHz · 实时看板"
RECORDINGS_DIR = Path(__file__).resolve().parents[1] / "recordings"

SOURCE_ROUTES = (("serial", "串口直连"), ("replay", "回放"), ("demo", "演示"))

DISTANCE_SERIES = [
    {"attr": "moving_cm", "label": "运动距离", "color_key": "moving", "fill": False},
    {"attr": "static_cm", "label": "静止距离", "color_key": "static", "fill": False},
    {"attr": "detect_cm", "label": "探测距离", "color_key": "detect", "fill": False},
]
ENERGY_SERIES = [
    {"attr": "moving_energy", "label": "运动能量", "color_key": "moving", "fill": True},
    {"attr": "static_energy", "label": "静止能量", "color_key": "static", "fill": True},
]


def format_speed_label(speed: float) -> str:
    """1.0 -> '1×'，0.5 -> '0.5×'。"""
    try:
        value = float(speed)
    except (TypeError, ValueError):
        value = 1.0
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return f"{text}×"


class LogoBadge(QWidget):
    """AppBar 品牌徽标：渐变圆角方块 + 雷达弧线。"""

    def __init__(self, palette: dict, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._palette = dict(palette)
        self.setFixedSize(36, 36)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_palette(self, palette: dict) -> None:
        self._palette = dict(palette)
        self.update()

    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 10.0, 10.0)
        gradient = QLinearGradient(rect.topLeft(), rect.bottomRight())
        gradient.setColorAt(0.0, QColor(self._palette["accent"]))
        gradient.setColorAt(1.0, QColor(self._palette["accent_alt"]))
        painter.fillPath(path, QBrush(gradient))

        cx = self.width() * 0.5
        cy = self.height() * 0.58
        pen = QPen(QColor(255, 255, 255, 225))
        pen.setWidthF(1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for radius in (5.0, 9.5):
            painter.drawArc(QRectF(cx - radius, cy - radius, radius * 2, radius * 2), 0, 180 * 16)
        painter.drawLine(QPointF(cx, cy), QPointF(cx + 7.6, cy - 7.6))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(255, 255, 255, 245))
        painter.drawEllipse(QPointF(cx, cy), 2.3, 2.3)
        painter.end()


class AppBar(PanelCard):
    """顶栏：品牌、连接状态药丸、数据源分段控件、主题切换按钮。"""

    def __init__(self, palette: dict | None = None, parent: QWidget | None = None) -> None:
        super().__init__(palette=palette, parent=parent, radius=14, margins=(12, 8, 12, 8), spacing=0)
        self.setFixedHeight(56)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        self._layout.addLayout(row)

        self.logo = LogoBadge(self._palette, self)
        row.addWidget(self.logo)

        title_box = QVBoxLayout()
        title_box.setContentsMargins(0, 0, 0, 0)
        title_box.setSpacing(0)
        self.title_label = QLabel("RadarScope", self)
        self.title_label.setFont(ui_font(17, QFont.DemiBold))
        self.subtitle_label = QLabel(APP_SUBTITLE, self)
        self.subtitle_label.setFont(ui_font(10))
        title_box.addWidget(self.title_label)
        title_box.addWidget(self.subtitle_label)
        row.addLayout(title_box)

        row.addStretch(1)

        self.status_pill = StatusPill("未连接", "idle", palette=self._palette, parent=self)
        row.addWidget(self.status_pill)

        self.source_selector = SegmentedWidget(self)
        self.source_selector.setFixedHeight(32)
        try:
            self.source_selector.setItemFontSize(11)
        except AttributeError:
            pass
        for route, text in SOURCE_ROUTES:
            self.source_selector.addItem(route, text)
        self.source_selector.setCurrentItem("demo")
        self.source_selector.setToolTip("选择数据源：串口直连 / 回放文件 / 演示数据")
        self.source_selector.installEventFilter(ToolTipFilter(self.source_selector, 350, ToolTipPosition.TOP))
        row.addWidget(self.source_selector)

        self.filter_label = QLabel("降噪", self)
        self.filter_label.setFont(ui_font(10))
        row.addWidget(self.filter_label)
        self.filter_btn = SwitchButton(self)
        self.filter_btn.setOnText("开")
        self.filter_btn.setOffText("关")
        self.filter_btn.setChecked(False)
        self.filter_btn.setToolTip(
            "降噪：距离中值滤波 + 能量 EMA + 状态去抖；原始帧与录制保持原值"
        )
        self.filter_btn.installEventFilter(ToolTipFilter(self.filter_btn, 300, ToolTipPosition.TOP))
        row.addWidget(self.filter_btn)

        self.theme_btn = TransparentToolButton(FluentIcon.BRIGHTNESS, self)
        self.theme_btn.setFixedSize(36, 36)
        self.theme_btn.setToolTip("切换深色 / 浅色主题")
        self.theme_btn.installEventFilter(ToolTipFilter(self.theme_btn, 250, ToolTipPosition.TOP))
        row.addWidget(self.theme_btn)

        self._on_palette_changed()

    def _on_palette_changed(self) -> None:
        p = self._palette
        _set_label_color(self.title_label, p["text"])
        _set_label_color(self.subtitle_label, p["text_muted"])
        _set_label_color(self.filter_label, p["text_muted"])
        self.logo.set_palette(p)
        self.status_pill.set_palette(p)

    def set_connection(self, text: str, state: str) -> None:
        self.status_pill.set_status(text, state)

    def set_source_route(self, route: str) -> None:
        if self.source_selector.currentRouteKey() == route:
            return
        self.source_selector.blockSignals(True)
        try:
            self.source_selector.setCurrentItem(route)
        finally:
            self.source_selector.blockSignals(False)

    def source_route(self) -> str:
        return str(self.source_selector.currentRouteKey() or "demo")


class MainWindow(QWidget):
    """RadarScope 单页仪表盘主窗口（可直接构造 MainWindow(auto_start=False) 供测试喂数）。"""

    def __init__(self, auto_start: bool = True, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(APP_TITLE)
        self.setMinimumSize(1200, 760)
        self.resize(1440, 900)

        self._theme_manager: ThemeManager = get_theme_manager()
        set_theme_manager(self._theme_manager)
        if not self._theme_manager.applied:
            self._theme_manager.apply()
        self._palette: dict = self._theme_manager.palette

        # ---- 运行时状态 ----
        self._source_mode = "demo"
        self._active_source = None
        self._stats = None
        self._demo_running = False
        self._serial_port: str | None = None
        self._serial_baud: int = 256000
        self._serial_connected = False
        self._serial_connecting = False
        self._serial_error: str | None = None
        self.serial_source: SerialSource | None = None
        self._replay_loaded = False
        self._replay_path: str | None = None
        self._replay_playing = False
        self._replay_speed = 1.0
        self._recording = False
        self._recorder: Recorder | None = None
        self._filter_enabled = False
        self._sample_filter = SampleFilter()

        self._build_ui()
        self._init_sources()
        self._connect_signals()
        self._refresh_ports(notify=False)
        self.playback_bar.set_serial_mode(False)
        self.playback_bar.set_replay_enabled(False)
        self._apply_palette()
        self._refresh_pill()

        self._theme_manager.palette_changed.connect(self._on_palette_changed)
        if auto_start:
            self._start_demo()

    # ------------------------------------------------------------ 构建界面
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(0)

        self.splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.splitter.setHandleWidth(6)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStyleSheet(
            "QSplitter { background: transparent; } QSplitter::handle { background: transparent; }"
        )
        root.addWidget(self.splitter)

        self.dashboard = QWidget(self.splitter)
        self.dashboard.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        dash_layout = QVBoxLayout(self.dashboard)
        dash_layout.setContentsMargins(0, 0, 0, 0)
        dash_layout.setSpacing(8)

        self.app_bar = AppBar(self._palette, self.dashboard)
        dash_layout.addWidget(self.app_bar)

        self.kpi_row = KpiRow(self._palette, self.dashboard)
        dash_layout.addWidget(self.kpi_row)

        # 主可视化行：距离曲线(2) + 雷达态势(1) + 探测范围空间视图(1)
        main_row = QHBoxLayout()
        main_row.setContentsMargins(0, 0, 0, 0)
        main_row.setSpacing(10)
        self.distance_chart = ChartsPanel(
            title="距离曲线",
            series=DISTANCE_SERIES,
            y_min=0.0,
            y_max=600.0,
            unit="距离 (cm)",
            window_seconds=60,
            palette=self._palette,
            parent=self.dashboard,
        )
        self.proximity_view = ProximityView(self._palette, self.dashboard)
        self.proximity_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.range_space_view = RangeSpaceView(self._palette, self.dashboard)
        self.range_space_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        main_row.addWidget(self.distance_chart, 2)
        main_row.addWidget(self.proximity_view, 1)
        main_row.addWidget(self.range_space_view, 1)
        dash_layout.addLayout(main_row, 13)

        # 次级行：左 2/3 能量曲线，右 1/3 链路健康 + 模拟灯
        secondary_row = QHBoxLayout()
        secondary_row.setContentsMargins(0, 0, 0, 0)
        secondary_row.setSpacing(10)
        self.energy_chart = ChartsPanel(
            title="能量曲线",
            series=ENERGY_SERIES,
            y_min=0.0,
            y_max=100.0,
            unit="能量 (%)",
            window_seconds=60,
            palette=self._palette,
            parent=self.dashboard,
        )
        self.health_card = HealthCard(self._palette, self.dashboard)
        self.health_card.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        secondary_row.addWidget(self.energy_chart, 2)
        secondary_row.addWidget(self.health_card, 1)
        dash_layout.addLayout(secondary_row, 10)

        self.playback_bar = PlaybackBar(self._palette, self.dashboard)
        dash_layout.addWidget(self.playback_bar)

        # 底部原始帧日志表（可拖动 QSplitter 调高）
        self.frame_table = FrameTable(self._palette, self.splitter)
        self.splitter.addWidget(self.dashboard)
        self.splitter.addWidget(self.frame_table)
        self.splitter.setStretchFactor(0, 1)
        self.splitter.setStretchFactor(1, 0)
        for index in (0, 1):
            self.splitter.setCollapsible(index, False)
        self.splitter.setSizes([690, 170])

    def _init_sources(self) -> None:
        self.replay_source = ReplaySource(self)
        self._attach_base_source(self.replay_source)
        self.replay_source.progress_changed.connect(self._on_replay_progress)
        self.replay_source.playback_state_changed.connect(self._on_replay_playing)
        self.replay_source.file_loaded.connect(self._on_replay_file_loaded)
        self.replay_source.seeked.connect(self._on_replay_seeked)

        self.demo_source = DemoSource(self)
        self._attach_base_source(self.demo_source)

    def _attach_base_source(self, source) -> None:
        # 绑定 MainWindow 方法作为槽：跨线程信号由 Qt 自动排队到 GUI 线程，sender() 用于过滤旧源
        source.sample_received.connect(self._on_source_sample)
        source.stats_changed.connect(self._on_source_stats)
        source.status_changed.connect(self._on_source_status)
        source.error.connect(self._on_source_error)

    def _connect_signals(self) -> None:
        self.app_bar.theme_btn.clicked.connect(self.toggle_theme)
        self.app_bar.source_selector.currentItemChanged.connect(self._on_source_route_changed)
        self.app_bar.filter_btn.checkedChanged.connect(self._on_filter_toggled)

        bar = self.playback_bar
        bar.refresh_ports_requested.connect(self._on_refresh_ports_clicked)
        bar.connect_requested.connect(self._on_connect_clicked)
        bar.record_toggled.connect(self._on_record_toggled)
        bar.open_replay_requested.connect(self._on_open_replay_requested)
        bar.clear_log_requested.connect(self._on_clear_log_clicked)
        bar.export_screenshot_requested.connect(self._on_export_screenshot_clicked)
        bar.play_pause_requested.connect(self._on_play_pause_clicked)
        bar.seek_requested.connect(self._on_seek_requested)
        bar.speed_changed.connect(self._on_speed_changed)
        bar.loop_changed.connect(self._on_loop_changed)

    # ------------------------------------------------------------ 主题
    def toggle_theme(self) -> str:
        return self._theme_manager.toggle()

    def _on_palette_changed(self, palette: dict) -> None:
        self._palette = dict(palette)
        self._apply_palette()
        self.update()

    def _apply_palette(self) -> None:
        p = dict(self._palette)
        for widget in (
            self.app_bar,
            self.kpi_row,
            self.distance_chart,
            self.energy_chart,
            self.proximity_view,
            self.range_space_view,
            self.health_card,
            self.playback_bar,
            self.frame_table,
        ):
            widget.set_palette(p)

    def paintEvent(self, a0) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self._palette["bg"]))
        painter.end()

    # ------------------------------------------------------------ 公开数据入口
    def _process_sample(self, sample):
        """按当前降噪开关返回显示用 Sample（原始帧表/录制仍使用入参）。"""
        if self._filter_enabled:
            return self._sample_filter.process(sample)
        return sample

    def _on_filter_toggled(self, checked: bool) -> None:
        self._filter_enabled = bool(checked)
        self._sample_filter.reset()

    def on_sample(self, sample) -> None:
        """喂入一帧 Sample：更新 KPI、曲线、雷达、健康/灯效、帧表，并写入录制。"""
        display = self._process_sample(sample)
        self.kpi_row.update_sample(display)
        self.distance_chart.add_sample(display)
        self.energy_chart.add_sample(display)
        self.proximity_view.set_sample(display)
        self.range_space_view.set_sample(display)
        self.health_card.add_sample(display, int(time.time() * 1000))
        self.frame_table.add_sample(sample)
        if self._recording and self._recorder is not None:
            try:
                self._recorder.write(sample)
            except Exception as exc:  # 写入失败不拖垮界面
                recorder = self._recorder
                self._recorder = None
                self._recording = False
                try:
                    recorder.stop()
                except Exception:
                    pass
                self.playback_bar.set_recording(False)
                InfoBar.error("录制写入失败", str(exc), duration=4500, parent=self)

    def update_sample(self, sample) -> None:
        self.on_sample(sample)

    def update_stats(self, stats) -> None:
        """更新链路统计（帧率、帧数、坏帧/resync、字节、最后帧时间）。"""
        self._stats = stats
        self.kpi_row.update_stats(stats)
        self.health_card.update_stats(stats)
        self._refresh_pill()

    def set_connection(self, text: str, state: str) -> None:
        self.app_bar.set_connection(text, state)
        self.kpi_row.set_connection(text, state)

    # ------------------------------------------------------------ 状态药丸
    def _refresh_pill(self) -> None:
        stats = self._stats
        fps = float(getattr(stats, "fps", 0.0) or 0.0) if stats is not None else 0.0
        if self._source_mode == "serial":
            if self._serial_error:
                self.set_connection("串口错误", "error")
            elif self._serial_connecting:
                self.set_connection(f"正在连接 {self._serial_port or '串口'}…", "connecting")
            elif self._serial_connected:
                self.set_connection(f"{self._serial_port or '串口'} · {fps:.1f} Hz", "ok")
            else:
                self.set_connection("未连接", "idle")
            return
        if self._source_mode == "replay":
            speed_label = format_speed_label(self._replay_speed)
            if self._replay_loaded:
                if self._replay_playing:
                    self.set_connection(f"回放中 {speed_label}", "replay")
                else:
                    self.set_connection(f"回放暂停 {speed_label}", "warn")
            else:
                self.set_connection("回放 · 未加载", "idle")
            return
        if self._demo_running:
            shown_fps = fps if stats is not None else 10.0
            self.set_connection(f"演示模式 · {shown_fps:.1f} Hz", "demo")
        else:
            self.set_connection("未连接", "idle")

    # ------------------------------------------------------------ 缓冲与重置
    def _clear_stream_buffers(self) -> None:
        self._sample_filter.reset()
        self.distance_chart.clear()
        self.energy_chart.clear()
        self.proximity_view.clear()
        self.range_space_view.clear()
        self.frame_table.clear()

    def _reset_data_views(self) -> None:
        self._stats = None
        self._clear_stream_buffers()
        self.kpi_row.reset()
        self.health_card.reset()
        self._refresh_pill()

    # ------------------------------------------------------------ 数据源切换
    def _on_source_route_changed(self, route: str) -> None:
        if route not in ("serial", "replay", "demo"):
            return
        if route == self._source_mode and self._active_source is not None:
            return
        self._switch_source(route)

    def _stop_active_source(self) -> None:
        source = self._active_source
        self._active_source = None
        self._demo_running = False
        self._serial_connected = False
        self._serial_connecting = False
        if source is None:
            if self.serial_source is not None:
                stale = self.serial_source
                self.serial_source = None
                self._stop_and_dispose(stale)
            return
        if source is self.serial_source:
            self.serial_source = None
            self._stop_and_dispose(source)
        else:
            try:
                source.stop()
            except Exception as exc:
                print(f"[RadarScope] 停止数据源失败: {exc}", flush=True)

    def _stop_and_dispose(self, source) -> None:
        try:
            source.stop()
        except Exception as exc:
            print(f"[RadarScope] 停止串口数据源失败: {exc}", flush=True)
        try:
            source.deleteLater()
        except Exception:
            pass

    def _switch_source(self, mode: str) -> None:
        self._stop_active_source()
        self._source_mode = mode
        self._serial_error = None
        self.playback_bar.set_connected(False)
        self.playback_bar.set_serial_mode(mode == "serial")
        self.playback_bar.set_playback_playing(False)
        self.playback_bar.set_replay_enabled(False)
        self._reset_data_views()
        if mode == "demo":
            self._start_demo()
        elif mode == "replay":
            if self._replay_loaded:
                self._restore_replay_ready(start_playing=True)
            else:
                self._prompt_and_load_replay()
        else:
            self._refresh_pill()

    def _start_demo(self) -> None:
        self._active_source = self.demo_source
        self._demo_running = True
        self._stats = None
        self._serial_error = None
        self.playback_bar.set_connected(False)
        self.playback_bar.set_serial_mode(False)
        self.playback_bar.set_replay_enabled(False)
        self.demo_source.start()
        self._refresh_pill()

    # ------------------------------------------------------------ 串口
    def _refresh_ports(self, notify: bool = False) -> None:
        error: Exception | None = None
        try:
            ports = available_ports()
        except Exception as exc:
            ports = []
            error = exc
        found, _selected = self.playback_bar.set_ports(ports)
        if not notify:
            return
        if error is not None:
            InfoBar.error("扫描串口失败", str(error), duration=3500, parent=self)
        elif found:
            InfoBar.info("串口列表已刷新", f"发现 {len(ports)} 个串口", duration=1500, parent=self)
        else:
            InfoBar.warning("未发现串口", "请检查雷达 USB 连接与驱动后重试", duration=3000, parent=self)

    def _on_refresh_ports_clicked(self) -> None:
        self._refresh_ports(notify=True)

    def _on_connect_clicked(self) -> None:
        if self._source_mode != "serial":
            return
        if self._serial_connected or self._serial_connecting:
            self._disconnect_serial()
            return
        port = self.playback_bar.selected_port()
        if not port:
            InfoBar.warning(
                "未选择串口",
                "未发现可用串口，请检查雷达 USB 连接后点击刷新",
                duration=3500,
                parent=self,
            )
            return
        baud = self.playback_bar.selected_baud()
        self._stop_active_source()
        self._reset_data_views()
        self._serial_port = port
        self._serial_baud = baud
        self._serial_error = None
        self._serial_connecting = True
        self._serial_connected = False
        self.playback_bar.set_serial_mode(True)
        self.playback_bar.set_connected(False)
        self._refresh_pill()
        try:
            source = SerialSource(port, baud, parent=self)
        except Exception as exc:
            self._serial_connecting = False
            self._serial_error = f"无法创建串口数据源: {exc}"
            self._refresh_pill()
            InfoBar.error("串口错误", self._serial_error, duration=5000, parent=self)
            return
        self._attach_base_source(source)
        self.serial_source = source
        self._active_source = source
        self.playback_bar.connect_btn.setEnabled(False)  # 连接中禁用，避免重复点击
        try:
            source.start()
        except Exception as exc:
            self._mark_serial_failed(source, f"启动串口失败: {exc}", notify=True)

    def _disconnect_serial(self) -> None:
        self._stop_active_source()
        self._serial_error = None
        self._serial_connecting = False
        self.playback_bar.set_connected(False)
        self.playback_bar.set_serial_mode(self._source_mode == "serial")
        self._refresh_pill()

    def _mark_serial_failed(self, source, message: str, notify: bool = True) -> None:
        message = str(message or "串口错误")
        self._serial_error = message
        self._serial_connecting = False
        self._serial_connected = False
        if self._active_source is source:
            self._active_source = None
        if self.serial_source is source:
            self.serial_source = None
            self._stop_and_dispose(source)
        self.playback_bar.set_connected(False)
        if self._source_mode == "serial":
            self.playback_bar.set_serial_mode(True)
        self._refresh_pill()
        if notify:
            InfoBar.error("串口错误", message, duration=5000, parent=self)

    # ------------------------------------------------------------ 回放
    def _on_open_replay_requested(self) -> None:
        self._stop_active_source()
        self._source_mode = "replay"
        self._serial_error = None
        self.playback_bar.set_connected(False)
        self.playback_bar.set_serial_mode(False)
        self.playback_bar.set_playback_playing(False)
        self.playback_bar.set_replay_enabled(False)
        self.app_bar.set_source_route("replay")
        self._reset_data_views()
        self._prompt_and_load_replay()

    def _replay_start_dir(self) -> str:
        if RECORDINGS_DIR.is_dir():
            return str(RECORDINGS_DIR)
        return str(RECORDINGS_DIR.parent)

    def _prompt_and_load_replay(self) -> bool:
        path, _selected = QFileDialog.getOpenFileName(
            self,
            "打开回放文件",
            self._replay_start_dir(),
            "回放文件 (*.csv *.txt *.log);;所有文件 (*)",
        )
        if not path:
            self._restore_replay_after_cancel()
            return False
        return self._load_replay_file(path)

    def _replay_has_usable_file(self) -> bool:
        try:
            return bool(self._replay_loaded and int(getattr(self.replay_source, "frame_count", 0)) > 0)
        except (TypeError, ValueError):
            return False

    def _restore_replay_ready(self, start_playing: bool) -> None:
        if not self._replay_has_usable_file():
            self._replay_loaded = False
            self._replay_playing = False
            self._active_source = None
            self.playback_bar.set_replay_enabled(False)
            self.playback_bar.set_playback_playing(False)
            self._refresh_pill()
            return
        self._active_source = self.replay_source
        self.playback_bar.set_duration(self.replay_source.duration_ms, self.replay_source.frame_count)
        self.playback_bar.set_progress(0)
        self.playback_bar.set_playback_playing(False)
        self.playback_bar.set_replay_enabled(True)
        if start_playing:
            self.replay_source.start()
        self._refresh_pill()

    def _restore_replay_after_cancel(self) -> None:
        self._restore_replay_ready(start_playing=False)

    def _load_replay_file(self, path: str) -> bool:
        self._active_source = None
        self.playback_bar.set_playback_playing(False)
        try:
            self.replay_source.load_file(str(path))
        except Exception as exc:
            # 保留之前已加载的有效回放（load_file 校验失败时不会破坏旧数据）
            self._replay_loaded = self._replay_has_usable_file()
            if self._replay_loaded:
                self._restore_replay_ready(start_playing=False)
            else:
                self._active_source = None
                self.playback_bar.set_replay_enabled(False)
                self.playback_bar.set_playback_playing(False)
                self._refresh_pill()
            InfoBar.error("无法加载回放", str(exc), duration=4500, parent=self)
            return False
        # file_loaded 已同步更新 _replay_loaded / 时长 / 清空视图
        self._active_source = self.replay_source
        self.playback_bar.set_replay_enabled(True)
        self.replay_source.start()
        self._refresh_pill()
        return True

    def _on_replay_file_loaded(self, path: str, frame_count: int) -> None:
        self._replay_loaded = True
        self._replay_path = str(path)
        self._replay_speed = float(getattr(self.replay_source, "speed", 1.0) or 1.0)
        duration = int(getattr(self.replay_source, "duration_ms", 0) or 0)
        self.playback_bar.set_duration(duration, int(frame_count))
        self.playback_bar.set_progress(0)
        self.playback_bar.set_playback_playing(False)
        self.playback_bar.set_replay_enabled(True)
        self._reset_data_views()
        InfoBar.success(
            "回放文件已加载",
            f"{Path(path).name} · {int(frame_count)} 帧 · {format_mmss(duration)}",
            duration=2600,
            parent=self,
        )

    def _on_replay_progress(self, current_ms: int, duration_ms: int) -> None:
        if not self._replay_loaded:
            return
        self.playback_bar.set_progress(int(current_ms))

    def _on_replay_playing(self, playing: bool) -> None:
        self._replay_playing = bool(playing)
        self.playback_bar.set_playback_playing(self._replay_playing)
        self._refresh_pill()

    def _on_replay_seeked(self, _target_ms: int) -> None:
        self._clear_stream_buffers()

    def _on_play_pause_clicked(self) -> None:
        if self._source_mode != "replay" or not self._replay_loaded:
            return
        self._active_source = self.replay_source
        self.replay_source.toggle()

    def _on_seek_requested(self, fraction: float) -> None:
        if self._source_mode != "replay" or not self._replay_loaded:
            return
        self._active_source = self.replay_source
        self.replay_source.seek_fraction(float(fraction))

    def _on_speed_changed(self, speed: float) -> None:
        try:
            value = float(speed)
        except (TypeError, ValueError):
            value = 1.0
        self._replay_speed = value
        self.replay_source.set_speed(value)
        self._refresh_pill()

    def _on_loop_changed(self, enabled: bool) -> None:
        self.replay_source.set_looping(bool(enabled))

    # ------------------------------------------------------------ 基类信号槽
    def _on_source_sample(self, sample) -> None:
        source = self.sender()
        if source is not None and source is not self._active_source:
            return
        self.on_sample(sample)

    def _on_source_stats(self, stats) -> None:
        source = self.sender()
        if source is not self._active_source:
            return
        self.update_stats(stats)

    def _on_source_status(self, state: str, text: str) -> None:
        source = self.sender()
        if source is not self._active_source:
            return
        if state == "running":
            if source is self.demo_source:
                self._demo_running = True
                self._refresh_pill()
            elif source is self.serial_source:
                was_connecting = self._serial_connecting
                self._serial_connecting = False
                self._serial_connected = True
                self._serial_error = None
                self.playback_bar.set_connected(True)
                self._refresh_pill()
                if was_connecting:
                    InfoBar.success(
                        "串口已连接",
                        f"{self._serial_port} @ {self._serial_baud} · 等待 LD2410C 原始帧或 rx_receiver 日志（115200）",
                        duration=2200,
                        parent=self,
                    )
        elif state == "error":
            if source is self.serial_source:
                self._mark_serial_failed(source, text, notify=True)
            else:
                self._mark_source_error(source, text)
        self._refresh_pill()

    def _on_source_error(self, message: str) -> None:
        source = self.sender()
        if source is not self._active_source and source is not self.serial_source:
            return
        if source is self.serial_source:
            self._mark_serial_failed(source, message, notify=True)
        else:
            self._mark_source_error(source, message)

    def _mark_source_error(self, source, message: str) -> None:
        self._active_source = None
        self._demo_running = False
        try:
            source.stop()
        except Exception:
            pass
        self._refresh_pill()
        InfoBar.error("数据源错误", str(message), duration=4000, parent=self)

    # ------------------------------------------------------------ 工具条动作
    def _on_clear_log_clicked(self) -> None:
        self._clear_stream_buffers()
        InfoBar.info("已清空日志", "曲线、雷达视图与原始帧日志已清空", duration=1600, parent=self)

    def _screenshot_path(self) -> Path:
        directory = RECORDINGS_DIR / "screenshots"
        directory.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = directory / f"radar_{stamp}.png"
        index = 2
        while path.exists():
            path = directory / f"radar_{stamp}_{index}.png"
            index += 1
        return path

    def _on_export_screenshot_clicked(self) -> None:
        self.export_screenshot()

    def export_screenshot(self) -> Path | None:
        try:
            path = self._screenshot_path()
        except OSError as exc:
            InfoBar.error("截图失败", str(exc), duration=4000, parent=self)
            return None
        pixmap = self.grab()
        if pixmap.isNull() or not pixmap.save(str(path), "PNG"):
            InfoBar.error("截图失败", f"无法写入 {path}", duration=4000, parent=self)
            return None
        InfoBar.success("截图已保存", str(path), duration=4000, parent=self)
        return path

    def _on_record_toggled(self, active: bool) -> None:
        if active:
            if self._recording:
                return
            try:
                recorder = Recorder()
                path = recorder.start()
            except Exception as exc:
                print(f"[RadarScope] 开始录制失败: {exc}", flush=True)
                self._recording = False
                self._recorder = None
                self.playback_bar.set_recording(False)
                InfoBar.error("录制失败", str(exc), duration=4000, parent=self)
                return
            self._recorder = recorder
            self._recording = True
            self.playback_bar.set_recording(True)
            InfoBar.success("开始录制", str(path), duration=2000, parent=self)
            return
        if not self._recording and self._recorder is None:
            self.playback_bar.set_recording(False)
            return
        recorder = self._recorder
        self._recorder = None
        self._recording = False
        self.playback_bar.set_recording(False)
        if recorder is None:
            return
        try:
            info = recorder.stop() or {}
        except Exception as exc:
            print(f"[RadarScope] 停止录制失败: {exc}", flush=True)
            InfoBar.error("停止录制失败", str(exc), duration=4000, parent=self)
            return
        path = info.get("path") or getattr(recorder, "path", "")
        frames = info.get("frame_count", getattr(recorder, "frame_count", 0))
        InfoBar.success("录制已保存", f"{path} · {frames} 帧", duration=4000, parent=self)

    # ------------------------------------------------------------ 关闭清理
    def closeEvent(self, a0) -> None:
        try:
            self._theme_manager.palette_changed.disconnect(self._on_palette_changed)
        except (TypeError, RuntimeError):
            pass
        if self._recorder is not None:
            recorder = self._recorder
            self._recorder = None
            self._recording = False
            try:
                recorder.stop()
            except Exception as exc:
                print(f"[RadarScope] 关闭时停止录制失败: {exc}", flush=True)
        try:
            self._stop_active_source()
        except Exception as exc:
            print(f"[RadarScope] 关闭时停止数据源失败: {exc}", flush=True)
        for source in (self.replay_source, self.demo_source):
            try:
                source.stop()
            except Exception as exc:
                print(f"[RadarScope] 关闭时停止数据源失败: {exc}", flush=True)
        super().closeEvent(a0)


__all__ = ["AppBar", "LogoBadge", "MainWindow", "RECORDINGS_DIR", "format_speed_label"]
