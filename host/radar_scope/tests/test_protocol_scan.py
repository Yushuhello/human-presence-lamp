import sys
import unittest
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_HOST_DIR), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import protocol  # noqa: E402

REAL_FRAME = bytes.fromhex("F4F3F2F10D0002AA034900643F006420005500F8F7F6F5")
EXAMPLE_FRAME = bytes.fromhex("F4F3F2F10D0002AA0251000000003B00005500F8F7F6F5")
EMPTY_STATS = {"bad_tail": 0, "junk_bytes": 0, "bad_len": 0}


class ProtocolScanTests(unittest.TestCase):
    def test_scan_raw_and_stats(self):
        scanned, remaining, stats = protocol.scan_ld2410c_frames(EXAMPLE_FRAME)
        self.assertEqual(len(scanned), 1)
        payload, raw = scanned[0]
        self.assertEqual(raw, EXAMPLE_FRAME)
        self.assertEqual(remaining, b"")
        self.assertEqual(stats, EMPTY_STATS)
        self.assertEqual(payload["state"], protocol.STATE_STATIC)
        self.assertEqual(payload["moving_distance_cm"], 81)
        self.assertEqual(payload["static_energy"], 59)

    def test_half_frame_resync(self):
        scanned, remaining, stats = protocol.scan_ld2410c_frames(REAL_FRAME[:7])
        self.assertEqual(scanned, [])
        self.assertEqual(remaining, REAL_FRAME[:7])
        self.assertEqual(stats, EMPTY_STATS)

        scanned, remaining, stats = protocol.scan_ld2410c_frames(remaining + REAL_FRAME[7:])
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0][1], REAL_FRAME)
        self.assertEqual(remaining, b"")
        self.assertEqual(stats, EMPTY_STATS)

    def test_junk_bytes_and_partial_header_suffix(self):
        stream = b"\x12\x34" + EXAMPLE_FRAME + b"\x99\xF4\xF3"
        scanned, remaining, stats = protocol.scan_ld2410c_frames(stream)
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0][1], EXAMPLE_FRAME)
        self.assertEqual(remaining, b"\xF4\xF3")
        self.assertEqual(stats["junk_bytes"], 3)
        self.assertEqual(stats["bad_tail"], 0)
        self.assertEqual(stats["bad_len"], 0)

    def test_bad_tail_counted_and_resync(self):
        bad_tail = bytearray(EXAMPLE_FRAME)
        bad_tail[-1] = 0x00
        bad_bytes = bytes(bad_tail)

        scanned, remaining, stats = protocol.scan_ld2410c_frames(bad_bytes)
        self.assertEqual(scanned, [])
        self.assertEqual(remaining, b"")
        self.assertEqual(stats["bad_tail"], 1)

        scanned, remaining, stats = protocol.scan_ld2410c_frames(bad_bytes + EXAMPLE_FRAME)
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0][1], EXAMPLE_FRAME)
        self.assertEqual(remaining, b"")
        self.assertEqual(stats["bad_tail"], 1)
        self.assertEqual(stats["junk_bytes"], len(bad_bytes))

    def test_oversized_length_fake_header(self):
        fake_hdr = protocol.LD_HEADER + (999).to_bytes(2, "little") + b"\x00" * 10
        scanned, remaining, stats = protocol.scan_ld2410c_frames(fake_hdr + EXAMPLE_FRAME)
        self.assertEqual(len(scanned), 1)
        self.assertEqual(scanned[0][1], EXAMPLE_FRAME)
        self.assertEqual(remaining, b"")
        self.assertEqual(stats["bad_len"], 1)
        self.assertEqual(stats["junk_bytes"], len(fake_hdr))

    def test_engineering_frame_ignored(self):
        eng = bytearray(EXAMPLE_FRAME)
        eng[6] = protocol.LD_TYPE_ENGINEERING
        scanned, remaining, stats = protocol.scan_ld2410c_frames(bytes(eng))
        self.assertEqual(scanned, [])
        self.assertEqual(remaining, b"")
        self.assertEqual(stats, EMPTY_STATS)
        # 旧接口行为保持不变
        frames, rest = protocol.parse_ld2410c_frames(bytes(eng))
        self.assertEqual(frames, [])
        self.assertEqual(rest, b"")

    def test_pack_roundtrip(self):
        packed = protocol.pack_ld2410c_normal_frame(3, 73, 100, 63, 100, 32)
        self.assertEqual(len(packed), 23)
        self.assertEqual(packed, REAL_FRAME)

        scanned, remaining, stats = protocol.scan_ld2410c_frames(packed)
        self.assertEqual(remaining, b"")
        self.assertEqual(stats, EMPTY_STATS)
        self.assertEqual(len(scanned), 1)
        payload, raw = scanned[0]
        self.assertEqual(raw, packed)
        self.assertEqual(
            payload,
            {
                "data_type": 0x02,
                "state": 3,
                "moving_distance_cm": 73,
                "moving_energy": 100,
                "static_distance_cm": 63,
                "static_energy": 100,
                "detection_distance_cm": 32,
            },
        )
        frames, rest = protocol.parse_ld2410c_frames(packed)
        self.assertEqual(frames, [payload])
        self.assertEqual(rest, b"")

    def test_pack_rejects_invalid_values(self):
        with self.assertRaises(ValueError):
            protocol.pack_ld2410c_normal_frame(4, 0, 0, 0, 0, 0)
        with self.assertRaises(ValueError):
            protocol.pack_ld2410c_normal_frame(1, 0, 101, 0, 0, 0)
        with self.assertRaises(ValueError):
            protocol.pack_ld2410c_normal_frame(1, 70000, 0, 0, 0, 0)


if __name__ == "__main__":
    unittest.main()
