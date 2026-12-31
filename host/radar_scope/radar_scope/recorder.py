"""RadarScope 录制与回放文件读写（CSV / 文本日志）。"""

from __future__ import annotations

import csv
import re
import sys
import time
from datetime import datetime
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[3]
_TOOLS_DIR = _REPO_ROOT / "tools"
if str(_TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(_TOOLS_DIR))

import protocol  # noqa: E402

from .models import Sample  # noqa: E402

CSV_COLUMNS = [
    "timestamp_ms",
    "iso_time",
    "state",
    "state_name",
    "moving_cm",
    "moving_energy",
    "static_cm",
    "static_energy",
    "detect_cm",
    "raw_hex",
]

_DEFAULT_DIR = Path(__file__).resolve().parents[1] / "recordings"
_RAW_LINE_RE = re.compile(r"raw\(\s*\d+\s*\)\s*:\s*([0-9A-Fa-f ]+)")
_HEX_TOKEN_RE = re.compile(r"^[0-9A-Fa-f]{2}$")
_TEXT_LOG_INTERVAL_MS = 100  # 文本日志无时间戳，按 10Hz 合成相对时间


class Recorder:
    """把 Sample 追加写入 UTF-8 CSV；每 10 帧或 1 秒 flush。"""

    def __init__(self, directory: str | Path | None = None) -> None:
        self.directory = Path(directory) if directory is not None else _DEFAULT_DIR
        self.path: Path | None = None
        self.frame_count = 0
        self.duration_ms = 0
        self._file = None
        self._writer = None
        self._first_ts: int | None = None
        self._last_ts: int | None = None
        self._frames_since_flush = 0
        self._last_flush = 0.0

    def start(self, path: str | Path | None = None) -> Path:
        if self._file is not None:
            self.stop()
        if path is None:
            self.directory.mkdir(parents=True, exist_ok=True)
            target = self.directory / f"radar_{datetime.now().strftime('%Y%m%d_%H%M%S')}.csv"
        else:
            target = Path(path)
            target.parent.mkdir(parents=True, exist_ok=True)
        self.path = target
        self.frame_count = 0
        self.duration_ms = 0
        self._first_ts = None
        self._last_ts = None
        self._frames_since_flush = 0
        self._last_flush = time.monotonic()
        self._file = open(target, "w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(CSV_COLUMNS)
        self._file.flush()
        return target

    def write(self, sample: Sample) -> None:
        if self._file is None or self._writer is None:
            raise RuntimeError("Recorder 尚未 start()")
        row = sample.to_row()
        self._writer.writerow([row[c] for c in CSV_COLUMNS])
        self.frame_count += 1
        if self._first_ts is None:
            self._first_ts = sample.timestamp_ms
        self._last_ts = sample.timestamp_ms
        self.duration_ms = max(0, self._last_ts - self._first_ts)
        self._frames_since_flush += 1
        now = time.monotonic()
        if self._frames_since_flush >= 10 or (now - self._last_flush) >= 1.0:
            self._file.flush()
            self._frames_since_flush = 0
            self._last_flush = now

    def stop(self) -> dict:
        if self._file is not None:
            try:
                self._file.flush()
            finally:
                self._file.close()
        self._file = None
        self._writer = None
        if self._first_ts is not None and self._last_ts is not None:
            self.duration_ms = max(0, self._last_ts - self._first_ts)
        return {
            "path": str(self.path) if self.path is not None else "",
            "frame_count": self.frame_count,
            "duration_ms": self.duration_ms,
        }

    def __enter__(self) -> "Recorder":
        if self._file is None:
            self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> bool:
        self.stop()
        return False


def load_csv(path: str | Path) -> list[Sample]:
    """读取录制 CSV；格式/字段非法时抛 ValueError。"""
    try:
        with open(path, "r", newline="", encoding="utf-8-sig") as fp:
            reader = csv.DictReader(fp)
            if reader.fieldnames is None:
                raise ValueError("CSV 缺少表头")
            missing = [c for c in CSV_COLUMNS if c not in reader.fieldnames]
            if missing:
                raise ValueError(f"CSV 缺少列: {', '.join(missing)}")
            samples: list[Sample] = []
            for line_no, row in enumerate(reader, start=2):
                try:
                    timestamp_ms = int(row["timestamp_ms"])
                    state = int(row["state"])
                    moving_cm = int(row["moving_cm"])
                    moving_energy = int(row["moving_energy"])
                    static_cm = int(row["static_cm"])
                    static_energy = int(row["static_energy"])
                    detect_cm = int(row["detect_cm"])
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"CSV 第 {line_no} 行数值非法: {exc}") from exc
                if state not in (0, 1, 2, 3):
                    raise ValueError(f"CSV 第 {line_no} 行 state 非法: {state}")
                if min(moving_cm, moving_energy, static_cm, static_energy, detect_cm) < 0:
                    raise ValueError(f"CSV 第 {line_no} 行存在负值")
                samples.append(
                    Sample(
                        timestamp_ms=timestamp_ms,
                        state=state,
                        moving_cm=moving_cm,
                        moving_energy=moving_energy,
                        static_cm=static_cm,
                        static_energy=static_energy,
                        detect_cm=detect_cm,
                        raw_hex=(row.get("raw_hex") or "").strip(),
                    )
                )
            return samples
    except OSError as exc:
        raise ValueError(f"无法读取 CSV: {exc}") from exc
    except csv.Error as exc:
        raise ValueError(f"CSV 解析失败: {exc}") from exc


def import_text_log(path: str | Path) -> list[Sample]:
    """解析文本日志中的 `raw(NN): F4 F3 ...` 行；无时间戳按 10Hz 合成相对时间。"""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise ValueError(f"无法读取文本日志: {exc}") from exc

    frames: list[tuple[dict, bytes]] = []
    for line_no, line in enumerate(text.splitlines(), start=1):
        match = _RAW_LINE_RE.search(line)
        if match is None:
            continue
        tokens = match.group(1).split()
        if not tokens or any(_HEX_TOKEN_RE.match(tok) is None for tok in tokens):
            raise ValueError(f"文本日志第 {line_no} 行 raw hex 非法")
        raw_bytes = bytes.fromhex("".join(tokens))
        scanned, remaining, stats = protocol.scan_ld2410c_frames(raw_bytes)
        if remaining or stats["bad_tail"] or stats["junk_bytes"] or stats["bad_len"]:
            raise ValueError(f"文本日志第 {line_no} 行不是完整合法的 LD2410C 帧")
        # 合法的工程帧等非普通帧被 scan 忽略，frames 为空时跳过
        frames.extend(scanned)

    if not frames:
        raise ValueError("文本日志中未找到合法的 raw(...) 帧行")

    base_ms = int(time.time() * 1000)
    samples: list[Sample] = []
    for idx, (payload, raw) in enumerate(frames):
        rel_ms = idx * _TEXT_LOG_INTERVAL_MS
        sample = Sample(
            timestamp_ms=base_ms + rel_ms,
            state=payload["state"],
            moving_cm=payload["moving_distance_cm"],
            moving_energy=payload["moving_energy"],
            static_cm=payload["static_distance_cm"],
            static_energy=payload["static_energy"],
            detect_cm=payload["detection_distance_cm"],
            raw_hex=raw.hex(" ").upper(),
        )
        sample.rel_ms = rel_ms  # type: ignore[attr-defined]
        samples.append(sample)
    return samples
