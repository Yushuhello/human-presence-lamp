"""RadarScope 数据源实现：串口 / 回放 / 内置演示。"""

from __future__ import annotations

import bisect
import re
import sys
import threading
import time
from collections import deque
from pathlib import Path

from PyQt5.QtCore import QObject, QTimer, Qt, pyqtSignal
import serial
import serial.tools.list_ports

# 复用项目 tools/protocol.py
_REPO_ROOT = Path(__file__).resolve().parents[3]  # .../host/radar_scope/radar_scope -> repo root
_TOOLS_DIR = _REPO_ROOT / "tools"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import protocol  # noqa: E402

from . import recorder  # noqa: E402
from .models import (  # noqa: E402
    STATE_NONE,
    STATE_STATIC,
    STATE_MOVING,
    Sample,
    StreamStats,
)

DEFAULT_BAUD = 256000


def available_ports() -> list[tuple[str, str]]:
    """返回 [(device, description), ...]，按 COM 序号排序。"""
    ports = list(serial.tools.list_ports.comports())
    out = []
    for p in ports:
        desc = p.description or ""
        if p.vid is not None and p.pid is not None:
            desc = f"{desc} [VID:PID {p.vid:04X}:{p.pid:04X}]"
        out.append((p.device, desc))
    out.sort(key=lambda x: (len(x[0]), x[0]))
    return out


def default_port() -> str:
    """优先选择 CH343 / USB-SERIAL 口，否则第一个端口；无端口返回空串。"""
    ports = available_ports()
    for dev, desc in ports:
        d = desc.lower()
        if "ch343" in d or "usb-serial" in d or "usb serial" in d:
            return dev
    return ports[0][0] if ports else ""


def _stats_snapshot(parser_stats: StreamStats, fps: float = 0.0) -> StreamStats:
    return StreamStats(
        bytes_in=parser_stats.bytes_in,
        frames=parser_stats.frames,
        bad_tail=parser_stats.bad_tail,
        junk_bytes=parser_stats.junk_bytes,
        fps=fps,
    )


class Ld2410StreamParser:
    """增量解析 LD2410C 原始字节流。

    feed(chunk) -> list[Sample]；内部累计 StreamStats。
    """

    def __init__(self) -> None:
        self.buf = b""
        self.stats = StreamStats()

    def reset(self) -> None:
        self.buf = b""
        self.stats = StreamStats()

    def feed(self, chunk: bytes) -> list[Sample]:
        if not chunk:
            return []
        self.stats.bytes_in += len(chunk)
        self.buf += chunk
        scanned, remaining, frame_stats = protocol.scan_ld2410c_frames(self.buf)
        self.buf = remaining
        self.stats.bad_tail += int(frame_stats.get("bad_tail", 0))
        self.stats.junk_bytes += int(frame_stats.get("junk_bytes", 0))
        now_ms = int(time.time() * 1000)
        samples: list[Sample] = []
        for payload, raw in scanned:
            self.stats.frames += 1
            samples.append(
                Sample(
                    timestamp_ms=now_ms,
                    state=payload["state"],
                    moving_cm=payload["moving_distance_cm"],
                    moving_energy=payload["moving_energy"],
                    static_cm=payload["static_distance_cm"],
                    static_energy=payload["static_energy"],
                    detect_cm=payload["detection_distance_cm"],
                    raw_hex=raw.hex(" ").upper(),
                )
            )
        return samples


# rx_receiver.ino 调试日志：FRAME seq=139 state=3 dist=32cm movE=59 staE=100 flags=0x01
_RX_FRAME_RE = re.compile(
    r"FRAME\s+seq=(\d+)\s+state=(\d+)\s+dist=(\d+)cm\s+movE=(\d+)\s+staE=(\d+)\s+flags=0x([0-9A-Fa-f]{2})"
)
_RX_FRAME_HINT = "FRAME"


class ReceiverLogParser:
    """增量解析 ESP32-S3 rx_receiver 调试日志（ASCII 文本行）。

    rx_receiver 只打印综合探测距离 dist；无法区分运动/静止各自距离，
    因此按状态把 dist 映射到 moving_cm / static_cm（state 含运动/静止时）。
    """

    def __init__(self) -> None:
        self._buf = ""
        self.stats = StreamStats()

    def reset(self) -> None:
        self._buf = ""
        self.stats = StreamStats()

    def feed(self, chunk: bytes) -> list[Sample]:
        if not chunk:
            return []
        self.stats.bytes_in += len(chunk)
        self._buf += chunk.decode("utf-8", errors="replace").replace("\r", "\n")
        lines = self._buf.split("\n")
        self._buf = lines.pop()
        if len(self._buf) > 4096:  # 防止长时间无换行的垃圾数据无限累积
            self.stats.junk_bytes += len(self._buf.encode("utf-8"))
            self._buf = ""

        samples: list[Sample] = []
        now_ms = int(time.time() * 1000)
        for raw_line in lines:
            line = raw_line.strip()
            if not line:
                continue
            match = _RX_FRAME_RE.search(line)
            if match is None:
                # 含 FRAME 但不合法 -> 坏帧行；启动信息/STATUS/CONNECT 等按普通日志计入 junk
                if _RX_FRAME_HINT in line:
                    self.stats.bad_tail += 1
                else:
                    self.stats.junk_bytes += len(raw_line.encode("utf-8")) + 1
                continue
            _seq, state, dist, mov_e, sta_e, _flags = match.groups()
            state_i = int(state)
            dist_i = int(dist)
            mov_e_i = max(0, min(100, int(mov_e)))
            sta_e_i = max(0, min(100, int(sta_e)))
            if state_i not in (0, 1, 2, 3):
                self.stats.bad_tail += 1
                continue
            sample = Sample(
                timestamp_ms=now_ms,
                state=state_i,
                moving_cm=dist_i if state_i in (1, 3) else 0,
                moving_energy=mov_e_i,
                static_cm=dist_i if state_i in (2, 3) else 0,
                static_energy=sta_e_i,
                detect_cm=dist_i,
                raw_hex="",
            )
            self.stats.frames += 1
            samples.append(sample)
        return samples


class AutoSerialParser:
    """串口字节流自动识别：LD2410C 二进制帧（256000）或 rx_receiver 文本日志（115200）。"""

    def __init__(self) -> None:
        self.mode: str | None = None
        self._parser: Ld2410StreamParser | ReceiverLogParser | None = None
        self._pending = b""
        self._stats = StreamStats()

    @property
    def stats(self) -> StreamStats:
        return self._parser.stats if self._parser is not None else self._stats

    def reset(self) -> None:
        self.mode = None
        self._parser = None
        self._pending = b""
        self._stats = StreamStats()

    @staticmethod
    def _choose(chunk: bytes) -> tuple[str | None, Ld2410StreamParser | ReceiverLogParser | None]:
        head = chunk[:128]
        if not head:
            return None, None
        # LD2410C 帧头 F4 F3 F2 F1（或任何高位字节）→ 二进制帧；否则若基本可打印 → 文本日志
        if b"\xf4\xf3\xf2\xf1" in head or any(b >= 0x80 for b in head):
            return "binary", Ld2410StreamParser()
        printable = sum(1 for b in head if b in (9, 10, 13) or 32 <= b < 127)
        if printable >= max(1, int(len(head) * 0.8)):
            return "receiver_log", ReceiverLogParser()
        return None, None

    def feed(self, chunk: bytes) -> list[Sample]:
        if not chunk:
            return []
        if self.mode is None:
            self._pending += chunk
            mode, parser = self._choose(self._pending)
            if mode is None:
                if len(self._pending) < 512:
                    return []
                mode, parser = "binary", Ld2410StreamParser()
            self.mode = mode
            self._parser = parser
            chunk = self._pending
            self._pending = b""
        assert self._parser is not None
        return self._parser.feed(chunk)


class BaseSource(QObject):
    """数据源统一接口。"""

    sample_received = pyqtSignal(object)   # Sample
    stats_changed = pyqtSignal(object)     # StreamStats
    status_changed = pyqtSignal(str, str)  # (state: idle|running|paused|error, text)
    error = pyqtSignal(str)

    def start(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    def stop(self) -> None:  # pragma: no cover - interface
        raise NotImplementedError

    @property
    def name(self) -> str:
        return "Base"


class SerialSource(BaseSource):
    """串口直连 LD2410C 原始数据（后台读线程 + 丢弃启动垃圾数据）。"""

    def __init__(self, port: str, baud: int = DEFAULT_BAUD, discard_sec: float = 1.5,
                 parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.port = port
        self.baud = baud
        self.discard_sec = discard_sec
        self.stats = StreamStats()
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._ser = None
        self._ser_lock = threading.Lock()
        self._running = False

    @property
    def name(self) -> str:
        return "Serial"

    def start(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event = threading.Event()
        self.stats = StreamStats()
        self._running = True
        self._thread = threading.Thread(
            target=self._run, name=f"SerialSource({self.port})", daemon=True
        )
        self._thread.start()

    def _run(self) -> None:
        parser = AutoSerialParser()
        try:
            ser = serial.Serial(self.port, self.baud, timeout=0.05)
        except Exception as exc:  # 端口不存在/被占用/参数错误
            msg = f"打开串口 {self.port} 失败: {exc}"
            self._running = False
            self.error.emit(msg)
            self.status_changed.emit("error", msg)
            return

        with self._ser_lock:
            self._ser = ser
        self.status_changed.emit("running", "串口已连接")  # 自动识别二进制帧/接收端日志

        opened = time.monotonic()
        discard_until = opened + max(0.0, float(self.discard_sec))
        parse_start: float | None = None
        last_stats_emit = opened
        window: deque[float] = deque()

        try:
            while not self._stop_event.is_set():
                try:
                    waiting = ser.in_waiting
                    chunk = ser.read(waiting if waiting > 0 else 1)
                except Exception as exc:
                    if not self._stop_event.is_set():
                        msg = f"串口读取失败: {exc}"
                        self.error.emit(msg)
                        self.status_changed.emit("error", msg)
                    break

                now = time.monotonic()
                if now < discard_until:
                    if chunk:
                        parser.stats.bytes_in += len(chunk)
                    continue

                if parse_start is None:
                    parse_start = now
                    last_stats_emit = now

                if chunk:
                    for sample in parser.feed(chunk):
                        window.append(now)
                        self.sample_received.emit(sample)

                if now - last_stats_emit >= 0.5:
                    last_stats_emit = now
                    while window and now - window[0] > 1.0:
                        window.popleft()
                    elapsed = min(1.0, max(0.001, now - parse_start))
                    snapshot = _stats_snapshot(parser.stats, len(window) / elapsed)
                    self.stats = snapshot
                    self.stats_changed.emit(snapshot)
        finally:
            with self._ser_lock:
                if self._ser is ser:
                    self._ser = None
            try:
                ser.close()
            except Exception:
                pass
            self._running = False

    def stop(self) -> None:
        self._stop_event.set()
        with self._ser_lock:
            ser = self._ser
            self._ser = None
        if ser is not None:
            try:
                ser.close()
            except Exception:
                pass
        thread = self._thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=0.5)
        self._thread = None
        was_running = self._running
        self._running = False
        if was_running or thread is not None:
            self.status_changed.emit("idle", "串口已停止")


class ReplaySource(BaseSource):
    """回放录制 CSV 或文本日志；按相对时间戳用 QTimer 推送样本。"""

    progress_changed = pyqtSignal(int, int)
    playback_state_changed = pyqtSignal(bool)
    file_loaded = pyqtSignal(str, int)
    seeked = pyqtSignal(int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.path = ""
        self.frame_count = 0
        self.duration_ms = 0
        self.current_ms = 0
        self.playing = False
        self.speed = 1.0
        self._looping = False
        self._samples: list[Sample] = []
        self._rel_ms: list[int] = []
        self._next_index = 0
        self._file_pos_ms = 0.0
        self._last_now = time.monotonic()
        self._timer = QTimer(self)
        self._timer.setInterval(20)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._on_tick)

    @property
    def name(self) -> str:
        return "Replay"

    def load_file(self, path: str) -> int:
        file_path = Path(str(path))
        if not file_path.is_file():
            raise ValueError(f"回放文件不存在: {file_path}")
        try:
            with open(file_path, "r", encoding="utf-8-sig", errors="replace") as fp:
                first_line = fp.readline()
        except OSError as exc:
            raise ValueError(f"无法读取回放文件: {exc}") from exc

        is_csv = file_path.suffix.lower() == ".csv" or first_line.lstrip().startswith(
            recorder.CSV_COLUMNS[0] + ","
        )
        try:
            if is_csv:
                samples = recorder.load_csv(file_path)
            else:
                samples = recorder.import_text_log(file_path)
        except ValueError:
            raise
        except OSError as exc:
            raise ValueError(f"无法读取回放文件: {exc}") from exc
        if not samples:
            raise ValueError("回放文件中没有帧")

        was_playing = self.playing
        self._timer.stop()
        self.playing = False
        if was_playing:
            self.playback_state_changed.emit(False)

        first_ts = samples[0].timestamp_ms
        rel_ms: list[int] = []
        prev = 0
        for sample in samples:
            rel = max(0, sample.timestamp_ms - first_ts)
            if rel < prev:
                rel = prev
            prev = rel
            rel_ms.append(rel)
            sample.rel_ms = rel  # type: ignore[attr-defined]

        self.path = str(file_path)
        self._samples = samples
        self._rel_ms = rel_ms
        self.frame_count = len(samples)
        self.duration_ms = rel_ms[-1]
        self.current_ms = 0
        self._file_pos_ms = 0.0
        self._next_index = 0
        self._last_now = time.monotonic()

        self.file_loaded.emit(self.path, self.frame_count)
        self.progress_changed.emit(0, self.duration_ms)
        return self.frame_count

    def start(self) -> None:
        if not self._samples:
            return
        if not self.playing:
            self.play()

    def stop(self) -> None:
        was_playing = self.playing
        self._timer.stop()
        self.playing = False
        self._file_pos_ms = 0.0
        self._next_index = 0
        self.current_ms = 0
        if was_playing:
            self.playback_state_changed.emit(False)
        self.progress_changed.emit(0, self.duration_ms)
        self.status_changed.emit("idle", "回放已停止")

    def play(self) -> None:
        if not self._samples or self.playing:
            return
        if self._next_index >= len(self._samples) or (
            self.duration_ms > 0 and self._file_pos_ms >= self.duration_ms
        ):
            self._file_pos_ms = 0.0
            self._next_index = 0
            self.current_ms = 0
            self.progress_changed.emit(0, self.duration_ms)
            self.seeked.emit(0)
        self.playing = True
        self._last_now = time.monotonic()
        self._timer.start()
        self.playback_state_changed.emit(True)
        self.status_changed.emit("running", "回放中")

    def pause(self) -> None:
        if not self.playing:
            return
        self._advance()
        if not self.playing:
            return
        self._timer.stop()
        self.playing = False
        self.current_ms = int(min(self._file_pos_ms, self.duration_ms))
        self.progress_changed.emit(self.current_ms, self.duration_ms)
        self.playback_state_changed.emit(False)
        self.status_changed.emit("paused", "已暂停")

    def toggle(self) -> None:
        self.pause() if self.playing else self.play()

    def set_speed(self, speed: float) -> None:
        value = float(speed)
        if value <= 0:
            value = 0.01
        self.speed = value
        if self.playing:
            self._last_now = time.monotonic()

    def seek_fraction(self, frac: float) -> None:
        if not self._samples:
            return
        try:
            value = float(frac)
        except (TypeError, ValueError):
            value = 0.0
        value = max(0.0, min(1.0, value))
        target = int(round(value * self.duration_ms))
        target = max(0, min(self.duration_ms, target))
        self._file_pos_ms = float(target)
        self._next_index = bisect.bisect_left(self._rel_ms, target)
        self.current_ms = target
        if self.playing:
            self._last_now = time.monotonic()
        self.seeked.emit(target)
        self.progress_changed.emit(target, self.duration_ms)

    def set_looping(self, loop: bool) -> None:
        self._looping = bool(loop)

    def _on_tick(self) -> None:
        if not self.playing:
            return
        self._advance()

    def _advance(self) -> None:
        now = time.monotonic()
        dt = max(0.0, now - self._last_now) * 1000.0 * self.speed
        self._last_now = now
        self._file_pos_ms += dt
        self._emit_due()

    def _emit_due(self) -> None:
        count = len(self._samples)
        while self._next_index < count and self._rel_ms[self._next_index] <= self._file_pos_ms:
            idx = self._next_index
            self._next_index += 1
            self.sample_received.emit(self._samples[idx])

        cur = int(min(self._file_pos_ms, self.duration_ms)) if self.duration_ms > 0 else 0
        if cur != self.current_ms:
            self.current_ms = cur
            self.progress_changed.emit(cur, self.duration_ms)

        if self._next_index >= count and self._file_pos_ms >= self.duration_ms:
            if self._looping:
                self._file_pos_ms = 0.0
                self._next_index = 0
                self.current_ms = 0
                self._last_now = time.monotonic()
                self.progress_changed.emit(0, self.duration_ms)
                self.seeked.emit(0)
            else:
                self._finish()

    def _finish(self) -> None:
        self._timer.stop()
        self.playing = False
        self._file_pos_ms = float(self.duration_ms)
        self._next_index = len(self._samples)
        self.current_ms = self.duration_ms
        self.progress_changed.emit(self.duration_ms, self.duration_ms)
        self.playback_state_changed.emit(False)
        self.status_changed.emit("paused", "回放结束")


class DemoSource(BaseSource):
    """内置演示数据源（10 Hz 循环剧本：无人→走近→静止→离开）。"""

    CYCLE_FRAMES = 110  # 2s + 4s + 3s + 2s @ 10Hz = 11s

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.stats = StreamStats()
        self._timer = QTimer(self)
        self._timer.setInterval(100)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._on_tick)
        self._frame_index = 0
        self._recent: deque[float] = deque()
        self._running = False
        self._started_at = 0.0
        self._last_stats_emit = 0.0

    @property
    def name(self) -> str:
        return "Demo"

    def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._frame_index = 0
        self.stats = StreamStats()
        self._recent.clear()
        now = time.monotonic()
        self._started_at = now
        self._last_stats_emit = now
        self._timer.start()
        self.status_changed.emit("running", "演示模式运行中")

    def stop(self) -> None:
        if not self._running and not self._timer.isActive():
            return
        self._running = False
        self._timer.stop()
        self.status_changed.emit("idle", "演示已停止")

    def _phase_values(self, cycle: int) -> tuple[int, int, int, int, int, int]:
        """返回 (state, moving_cm, moving_energy, static_cm, static_energy, detect_cm)。"""
        if cycle < 20:
            return STATE_NONE, 0, 0, 0, 0, 0
        if cycle < 60:  # 走近：4s，200→80cm，运动能量 70-100
            t = cycle - 20
            dist = int(round(200 - 120 * t / 39))
            energy = 70 + (t * 7) % 31
            return STATE_MOVING, dist, energy, 0, 0, dist
        if cycle < 90:  # 静止 80cm：3s
            t = cycle - 60
            energy = 80 + (t * 5) % 21
            return STATE_STATIC, 0, 0, 80, energy, 80
        return STATE_NONE, 0, 0, 0, 0, 0

    def _on_tick(self) -> None:
        if not self._running:
            return
        now = time.monotonic()
        cycle = self._frame_index % self.CYCLE_FRAMES
        state, moving_cm, moving_energy, static_cm, static_energy, detect_cm = self._phase_values(cycle)
        raw = protocol.pack_ld2410c_normal_frame(
            state, moving_cm, moving_energy, static_cm, static_energy, detect_cm
        )
        sample = Sample(
            timestamp_ms=int(time.time() * 1000),
            state=state,
            moving_cm=moving_cm,
            moving_energy=moving_energy,
            static_cm=static_cm,
            static_energy=static_energy,
            detect_cm=detect_cm,
            raw_hex=raw.hex(" ").upper(),
        )
        self._frame_index += 1
        self.stats.frames += 1
        self.stats.bytes_in += len(raw)
        self._recent.append(now)
        while self._recent and now - self._recent[0] > 1.0:
            self._recent.popleft()
        elapsed = max(0.001, min(1.0, now - self._started_at))
        self.stats.fps = round(len(self._recent) / elapsed, 1)
        self.sample_received.emit(sample)
        if now - self._last_stats_emit >= 0.45:
            self._last_stats_emit = now
            self.stats_changed.emit(_stats_snapshot(self.stats, self.stats.fps))
