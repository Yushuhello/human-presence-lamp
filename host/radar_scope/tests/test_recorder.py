import csv
import re
import sys
import tempfile
import unittest
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_HOST_DIR), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from radar_scope import recorder  # noqa: E402
from radar_scope.models import Sample  # noqa: E402

TEXT_LOG = _REPO_ROOT / "docs" / "logs" / "ld2410_test_20261231.txt"


def _sample(ts, state=3, moving_cm=59, moving_energy=100, static_cm=46,
            static_energy=100, detect_cm=42, raw_hex="F4 F3 F2 F1"):
    return Sample(ts, state, moving_cm, moving_energy, static_cm, static_energy, detect_cm, raw_hex)


class RecorderTests(unittest.TestCase):
    def test_csv_columns_order(self):
        self.assertEqual(
            recorder.CSV_COLUMNS,
            [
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
            ],
        )

    def test_csv_roundtrip_and_stop_info(self):
        with tempfile.TemporaryDirectory() as tmp:
            rec = recorder.Recorder(tmp)
            target = rec.start(Path(tmp) / "nested" / "capture.csv")
            self.assertTrue(target.parent.is_dir())
            samples = [
                _sample(1_700_000_000_000, raw_hex="F4 F3 F2 F1 0D"),
                _sample(1_700_000_000_100, state=1, moving_cm=120, moving_energy=88,
                        static_cm=0, static_energy=0, detect_cm=120, raw_hex="AA BB"),
                _sample(1_700_000_000_250, state=0, moving_cm=0, moving_energy=0,
                        static_cm=0, static_energy=0, detect_cm=0, raw_hex=""),
            ]
            for s in samples:
                rec.write(s)
            info = rec.stop()
            self.assertEqual(info["path"], str(target))
            self.assertEqual(info["frame_count"], 3)
            self.assertEqual(info["duration_ms"], 250)
            self.assertEqual(rec.path, target)
            self.assertEqual(rec.frame_count, 3)
            self.assertEqual(rec.duration_ms, 250)

            with open(target, "r", newline="", encoding="utf-8") as fp:
                reader = csv.reader(fp)
                header = next(reader)
                rows = list(reader)
            self.assertEqual(header, recorder.CSV_COLUMNS)
            self.assertEqual(len(rows), 3)

            loaded = recorder.load_csv(target)
            self.assertEqual(len(loaded), 3)
            for got, want in zip(loaded, samples):
                self.assertEqual(got.timestamp_ms, want.timestamp_ms)
                self.assertEqual(got.state, want.state)
                self.assertEqual(got.moving_cm, want.moving_cm)
                self.assertEqual(got.moving_energy, want.moving_energy)
                self.assertEqual(got.static_cm, want.static_cm)
                self.assertEqual(got.static_energy, want.static_energy)
                self.assertEqual(got.detect_cm, want.detect_cm)
                self.assertEqual(got.raw_hex, want.raw_hex)

    def test_default_filename_and_context_manager(self):
        with tempfile.TemporaryDirectory() as tmp:
            with recorder.Recorder(tmp) as rec:
                self.assertIsNotNone(rec.path)
                self.assertRegex(rec.path.name, r"^radar_\d{8}_\d{6}\.csv$")
                rec.write(_sample(10_000))
            self.assertEqual(rec.frame_count, 1)
            self.assertTrue(rec.path.is_file())
            self.assertTrue(str(rec.path).startswith(tmp))

    def test_import_text_log_repo_log(self):
        samples = recorder.import_text_log(TEXT_LOG)
        self.assertEqual(len(samples), 123)
        first = samples[0]
        self.assertEqual(
            (first.state, first.moving_cm, first.moving_energy,
             first.static_cm, first.static_energy, first.detect_cm),
            (3, 59, 100, 46, 100, 42),
        )
        last = samples[-1]
        self.assertEqual(
            (last.state, last.moving_cm, last.moving_energy,
             last.static_cm, last.static_energy, last.detect_cm),
            (3, 58, 58, 62, 100, 45),
        )
        self.assertTrue(first.raw_hex.startswith("F4 F3 F2 F1 0D 00 02 AA 03"))
        self.assertTrue(last.raw_hex.endswith("55 00 F8 F7 F6 F5"))
        self.assertEqual(first.raw_hex, first.raw_hex.upper())
        self.assertEqual(samples[1].timestamp_ms - samples[0].timestamp_ms, 100)
        self.assertEqual(samples[-1].timestamp_ms - samples[0].timestamp_ms, 122 * 100)
        self.assertEqual(first.rel_ms, 0)
        self.assertEqual(last.rel_ms, 122 * 100)

    def test_bad_data_raises_value_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            empty_log = Path(tmp) / "empty.txt"
            empty_log.write_text("no frames here\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                recorder.import_text_log(empty_log)

            bad_hex = Path(tmp) / "bad_hex.txt"
            bad_hex.write_text("FRAME #1 raw(23): F4 F3 ZZ\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                recorder.import_text_log(bad_hex)

            bad_tail = Path(tmp) / "bad_tail.txt"
            bad_tail.write_text(
                "FRAME #1 raw(23): F4 F3 F2 F1 0D 00 02 AA 02 51 00 00 00 00 3B 00 00 55 00 F8 F7 F6 F4\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                recorder.import_text_log(bad_tail)

            bad_csv = Path(tmp) / "bad.csv"
            bad_csv.write_text("foo,bar\n1,2\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                recorder.load_csv(bad_csv)

            bad_row = Path(tmp) / "bad_row.csv"
            bad_row.write_text(
                ",".join(recorder.CSV_COLUMNS) + "\n"
                "123,2024-01-01T00:00:00.000,9,未知,0,0,0,0,0,\n",
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                recorder.load_csv(bad_row)

            with self.assertRaises(ValueError):
                recorder.load_csv(Path(tmp) / "missing.csv")
            with self.assertRaises(ValueError):
                recorder.import_text_log(Path(tmp) / "missing.txt")


if __name__ == "__main__":
    unittest.main()
