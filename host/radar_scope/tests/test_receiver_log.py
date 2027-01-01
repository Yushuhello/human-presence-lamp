"""rx_receiver 调试日志解析与串口自动识别测试。"""

import sys
import unittest
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_HOST_DIR), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from PyQt5.QtCore import QCoreApplication  # noqa: E402

from radar_scope.sources import (  # noqa: E402
    AutoSerialParser,
    ReceiverLogParser,
)

_APP = QCoreApplication.instance() or QCoreApplication([])

REAL_FRAME = bytes.fromhex("F4F3F2F10D0002AA034900643F006420005500F8F7F6F5")


class ReceiverLogParserTests(unittest.TestCase):
    def test_single_frame_line_and_mapping(self):
        parser = ReceiverLogParser()
        out = parser.feed(b"FRAME seq=139 state=3 dist=32cm movE=59 staE=100 flags=0x01\n")
        self.assertEqual(len(out), 1)
        s = out[0]
        self.assertEqual((s.state, s.moving_cm, s.static_cm, s.detect_cm), (3, 32, 32, 32))
        self.assertEqual((s.moving_energy, s.static_energy), (59, 100))
        self.assertEqual(s.raw_hex, "")
        self.assertEqual(parser.stats.frames, 1)
        self.assertEqual(parser.stats.bad_tail, 0)
        self.assertEqual(parser.stats.bytes_in, len(b"FRAME seq=139 state=3 dist=32cm movE=59 staE=100 flags=0x01\n"))

    def test_chunked_crlf_noise_and_partial_line(self):
        parser = ReceiverLogParser()
        boot = b"ESP-ROM:esp32s3-20210327\r\nBuild:Mar 27 2021\r\nCONNECT: OK service=FFE0\r\n"
        self.assertEqual(parser.feed(boot), [])
        self.assertEqual(parser.stats.frames, 0)
        self.assertEqual(parser.stats.bad_tail, 0)
        self.assertGreater(parser.stats.junk_bytes, 0)

        # 上行只到 FRAME 字段，不应提前产出
        self.assertEqual(parser.feed(b"FRAME seq=7 state=1 dist=130cm movE=80"), [])
        out = parser.feed(b" staE=0 flags=0x01\r\nFRAME seq=8 state=2 dist=90cm movE=0 staE=60 flags=0x01\r\n")
        self.assertEqual(len(out), 2)
        s1, s2 = out
        self.assertEqual((s1.state, s1.moving_cm, s1.static_cm, s1.detect_cm), (1, 130, 0, 130))
        self.assertEqual((s1.moving_energy, s1.static_energy), (80, 0))
        self.assertEqual((s2.state, s2.moving_cm, s2.static_cm, s2.detect_cm), (2, 0, 90, 90))
        self.assertEqual((s2.moving_energy, s2.static_energy), (0, 60))
        self.assertEqual(parser.stats.frames, 2)
        self.assertEqual(parser.stats.bad_tail, 0)

        # 无换行的半行 + 尾随 LF 补齐
        parser2 = ReceiverLogParser()
        self.assertEqual(parser2.feed(b"FRAME seq=9 state=1 dist=100cm movE=50 staE=0 flags=0x01"), [])
        out2 = parser2.feed(b"\n")
        self.assertEqual(len(out2), 1)
        self.assertEqual(out2[0].detect_cm, 100)

    def test_state_mapping_and_energy_clamp(self):
        parser = ReceiverLogParser()
        out = parser.feed(
            b"FRAME seq=1 state=0 dist=0cm movE=0 staE=0 flags=0x01\n"
            b"FRAME seq=2 state=2 dist=88cm movE=150 staE=-3 flags=0x01\n"
        )
        # staE=-3 不符合正则，应记为坏帧
        self.assertEqual(len(out), 1)
        s = out[0]
        self.assertEqual((s.state, s.moving_cm, s.static_cm, s.detect_cm), (0, 0, 0, 0))
        self.assertEqual(parser.stats.bad_tail, 1)

        clamp = ReceiverLogParser()
        out2 = clamp.feed(b"FRAME seq=3 state=2 dist=88cm movE=150 staE=60 flags=0x01\n")
        self.assertEqual(len(out2), 1)
        self.assertEqual(out2[0].moving_energy, 100)
        self.assertEqual((out2[0].moving_cm, out2[0].static_cm, out2[0].detect_cm), (0, 88, 88))

    def test_malformed_frame_line_counted(self):
        parser = ReceiverLogParser()
        self.assertEqual(parser.feed(b"FRAME seq=bad\n"), [])
        self.assertEqual(parser.stats.frames, 0)
        self.assertEqual(parser.stats.bad_tail, 1)

    def test_reset(self):
        parser = ReceiverLogParser()
        parser.feed(b"FRAME seq=1 state=1 dist=100cm movE=50 staE=0 flags=0x01\n")
        parser.reset()
        self.assertEqual(parser.stats.frames, 0)
        self.assertEqual(parser.stats.bytes_in, 0)
        self.assertEqual(parser.feed(b"FRAME seq=2 state=1 dist=120cm movE=40 staE=0 flags=0x01\n")[0].detect_cm, 120)


class AutoSerialParserTests(unittest.TestCase):
    def test_detects_text_receiver_log(self):
        parser = AutoSerialParser()
        out = parser.feed(
            b"STATUS up=1234ms connected=1 notify=5 frames=4\n"
            b"FRAME seq=10 state=3 dist=45cm movE=70 staE=90 flags=0x01\n"
        )
        self.assertEqual(parser.mode, "receiver_log")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].state, 3)
        self.assertEqual(parser.stats.frames, 1)

    def test_detects_binary_ld2410_frame(self):
        parser = AutoSerialParser()
        self.assertEqual(parser.feed(REAL_FRAME[:7]), [])
        self.assertEqual(parser.mode, "binary")  # 首块含 F4 高位字节即可判定
        out = parser.feed(REAL_FRAME[7:])
        self.assertEqual(parser.mode, "binary")
        self.assertEqual(len(out), 1)
        self.assertEqual((out[0].state, out[0].detect_cm), (3, 32))

    def test_pending_nul_then_text_still_detects_log(self):
        parser = AutoSerialParser()
        self.assertEqual(parser.feed(b"\x00"), [])
        out = parser.feed(b"FRAME seq=11 state=1 dist=77cm movE=30 staE=0 flags=0x01\n")
        self.assertEqual(parser.mode, "receiver_log")
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0].detect_cm, 77)


if __name__ == "__main__":
    unittest.main()
