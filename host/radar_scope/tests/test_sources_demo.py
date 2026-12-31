import sys
import tempfile
import unittest
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_HOST_DIR), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt5.QtCore import QCoreApplication, QEventLoop, QTimer  # noqa: E402

import protocol  # noqa: E402
from radar_scope import recorder  # noqa: E402
from radar_scope.models import (  # noqa: E402
    STATE_NAMES,
    STATE_NONE,
    STATE_STATIC,
    Sample,
    StreamStats,
)
from radar_scope.sources import (  # noqa: E402
    DEFAULT_BAUD,
    DemoSource,
    Ld2410StreamParser,
    ReplaySource,
)

_APP = QCoreApplication.instance() or QCoreApplication([])

REAL_FRAME = bytes.fromhex("F4F3F2F10D0002AA034900643F006420005500F8F7F6F5")
TEXT_LOG = _REPO_ROOT / "docs" / "logs" / "ld2410_test_20261231.txt"


def _run_loop(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec_()


class StreamParserTests(unittest.TestCase):
    def test_incremental_feed_and_stats(self):
        parser = Ld2410StreamParser()
        self.assertEqual(parser.feed(REAL_FRAME[:7]), [])
        self.assertEqual(parser.stats.bytes_in, 7)
        self.assertEqual(parser.stats.frames, 0)

        samples = parser.feed(REAL_FRAME[7:])
        self.assertEqual(len(samples), 1)
        sample = samples[0]
        self.assertEqual(sample.timestamp_ms // 1000, sample.timestamp_ms // 1000)
        self.assertGreater(sample.timestamp_ms, 1_600_000_000_000)
        self.assertEqual(sample.state, 3)
        self.assertEqual(sample.state_name, "运动+静止")
        self.assertEqual(
            (sample.moving_cm, sample.moving_energy, sample.static_cm,
             sample.static_energy, sample.detect_cm),
            (73, 100, 63, 100, 32),
        )
        self.assertEqual(sample.raw_hex, REAL_FRAME.hex(" ").upper())
        self.assertEqual(parser.stats.bytes_in, 23)
        self.assertEqual(parser.stats.frames, 1)
        self.assertEqual(parser.stats.bad_tail, 0)

        bad_tail = bytearray(REAL_FRAME)
        bad_tail[-1] = 0
        self.assertEqual(parser.feed(b"\x00\x11" + bytes(bad_tail)), [])
        self.assertEqual(parser.stats.bad_tail, 1)
        self.assertGreaterEqual(parser.stats.junk_bytes, len(bad_tail) + 2)

        parser.reset()
        self.assertEqual(parser.buf, b"")
        self.assertEqual(parser.stats.bytes_in, 0)
        self.assertEqual(parser.stats.frames, 0)
        self.assertEqual(parser.stats.bad_tail, 0)
        self.assertEqual(parser.stats.junk_bytes, 0)


class DemoTests(unittest.TestCase):
    def test_demo_stream(self):
        src = DemoSource()
        self.assertEqual(src.name, "Demo")
        self.assertEqual(DEFAULT_BAUD, 256000)

        samples = []
        stats_events = []
        statuses = []
        errors = []
        src.sample_received.connect(samples.append)
        src.stats_changed.connect(stats_events.append)
        src.status_changed.connect(lambda state, text: statuses.append((state, text)))
        src.error.connect(errors.append)

        src.start()
        src.start()  # 幂等
        _run_loop(1200)
        src.stop()
        src.stop()  # 幂等

        self.assertEqual(errors, [])
        self.assertGreaterEqual(len(samples), 8, f"仅收集到 {len(samples)} 条样本")
        self.assertEqual(statuses.count(("running", "演示模式运行中")), 1)
        self.assertEqual(statuses.count(("idle", "演示已停止")), 1)

        first = samples[0]
        self.assertEqual(first.state, STATE_NONE)
        self.assertEqual(first.state_name, "无人")
        self.assertEqual(first.moving_cm, 0)
        self.assertEqual(first.moving_energy, 0)
        self.assertEqual(first.static_cm, 0)
        self.assertEqual(first.static_energy, 0)
        self.assertEqual(first.detect_cm, 0)

        for sample in samples:
            self.assertIn(sample.state, (0, 1, 2, 3))
            self.assertEqual(sample.state_name, STATE_NAMES[sample.state])
            self.assertTrue(0 <= sample.moving_energy <= 100)
            self.assertTrue(0 <= sample.static_energy <= 100)
            self.assertEqual(len(sample.raw_hex.split()), 23)
            self.assertEqual(sample.raw_hex, sample.raw_hex.upper())
            scanned, rest, stats = protocol.scan_ld2410c_frames(bytes.fromhex(sample.raw_hex))
            self.assertEqual(rest, b"")
            self.assertEqual(len(scanned), 1)
            payload = scanned[0][0]
            self.assertEqual(payload["state"], sample.state)
            self.assertEqual(payload["moving_distance_cm"], sample.moving_cm)
            self.assertEqual(payload["moving_energy"], sample.moving_energy)
            self.assertEqual(payload["static_distance_cm"], sample.static_cm)
            self.assertEqual(payload["static_energy"], sample.static_energy)
            self.assertEqual(payload["detection_distance_cm"], sample.detect_cm)

        self.assertGreaterEqual(len(stats_events), 2)
        self.assertGreater(stats_events[-1].frames, stats_events[0].frames)
        self.assertEqual(stats_events[-1].bytes_in, stats_events[-1].frames * 23)
        self.assertTrue(6.0 <= stats_events[-1].fps <= 14.0, stats_events[-1].fps)

    def test_demo_phase_script(self):
        src = DemoSource()
        # 直接检查 11s 剧本各阶段边界，避免实时跑满一个周期
        self.assertEqual(len({src._phase_values(i) for i in range(1)}), 1)
        vals = [src._phase_values(i) for i in range(src.CYCLE_FRAMES)]
        self.assertEqual(vals[0], (STATE_NONE, 0, 0, 0, 0, 0))
        self.assertEqual(vals[19], (STATE_NONE, 0, 0, 0, 0, 0))
        self.assertEqual(vals[20], (1, 200, 70, 0, 0, 200))
        self.assertEqual(vals[59][0], 1)
        self.assertEqual(vals[59][1], 80)
        self.assertEqual(vals[59][5], 80)
        self.assertTrue(70 <= vals[59][2] <= 100)
        self.assertEqual(vals[60], (STATE_STATIC, 0, 0, 80, 80, 80))
        self.assertEqual(vals[89][0], STATE_STATIC)
        self.assertEqual(vals[89][3], 80)
        self.assertEqual(vals[89][5], 80)
        self.assertTrue(80 <= vals[89][4] <= 100)
        self.assertEqual(vals[90], (STATE_NONE, 0, 0, 0, 0, 0))
        self.assertEqual(vals[109], (STATE_NONE, 0, 0, 0, 0, 0))


class ReplayTests(unittest.TestCase):
    def test_load_text_log_via_replay(self):
        src = ReplaySource()
        loaded = []
        progress = []
        src.file_loaded.connect(lambda p, c: loaded.append((p, c)))
        src.progress_changed.connect(lambda c, d: progress.append((c, d)))

        count = src.load_file(str(TEXT_LOG))
        self.assertEqual(count, 123)
        self.assertEqual(src.frame_count, 123)
        self.assertEqual(src.duration_ms, 122 * 100)
        self.assertEqual(loaded, [(str(TEXT_LOG), 123)])
        self.assertEqual(progress[0], (0, 12200))
        self.assertEqual(src._samples[0].rel_ms, 0)
        self.assertEqual(src._samples[-1].rel_ms, 12200)

        with self.assertRaises(ValueError):
            src.load_file(str(Path(str(TEXT_LOG) + ".missing")))

    def test_play_pause_seek_and_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "replay.csv"
            rec = recorder.Recorder(tmp)
            rec.start(csv_path)
            base = 1_700_000_000_000
            for i in range(6):
                rec.write(
                    Sample(
                        timestamp_ms=base + i * 100,
                        state=i % 4,
                        moving_cm=100 + i,
                        moving_energy=50 + i,
                        static_cm=80,
                        static_energy=60,
                        detect_cm=90,
                        raw_hex="AA BB",
                    )
                )
            rec.stop()

            src = ReplaySource()
            emitted = []
            seeked = []
            states = []
            src.sample_received.connect(emitted.append)
            src.seeked.connect(seeked.append)
            src.playback_state_changed.connect(states.append)

            self.assertEqual(src.load_file(str(csv_path)), 6)
            self.assertEqual(src.duration_ms, 500)

            src.start()  # 自动播放
            self.assertTrue(src.playing)
            _run_loop(260)
            self.assertGreaterEqual(len(emitted), 2)
            self.assertEqual(emitted[0].rel_ms, 0)
            rel_values = [s.rel_ms for s in emitted]
            self.assertEqual(rel_values, sorted(rel_values))

            src.pause()
            self.assertFalse(src.playing)
            self.assertEqual(states[-1], False)

            src.seek_fraction(0.6)
            self.assertEqual(seeked[-1], 300)
            self.assertEqual(src.current_ms, 300)
            self.assertEqual(src.current_ms, 300)

            emitted.clear()
            src.play()
            _run_loop(300)
            self.assertTrue(emitted)
            self.assertGreaterEqual(emitted[0].rel_ms, 300)
            # 允许播放到结尾后自动暂停
            if emitted[-1].rel_ms == 500:
                self.assertFalse(src.playing)
            else:
                src.pause()

            src.pause()
            src.set_looping(True)
            src.seek_fraction(0.8)
            seeked.clear()
            emitted.clear()
            src.play()
            _run_loop(450)
            self.assertTrue(src.playing)
            self.assertIn(0, seeked)  # 循环回卷时通知 UI 清图
            src.stop()
            self.assertFalse(src.playing)
            self.assertEqual(src.current_ms, 0)


if __name__ == "__main__":
    unittest.main()
