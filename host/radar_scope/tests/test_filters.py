import os
import sys
import unittest
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_HOST_DIR), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# 在测试模块导入阶段就创建 QApplication（offscreen），避免其他测试模块先建 QCoreApplication；
# 这样整套 discover 与单独运行 test_filters.py 都能覆盖 UI 集成测试。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from radar_scope import recorder  # noqa: E402
from radar_scope.filters import (  # noqa: E402
    DEFAULT_DISTANCE_WINDOW,
    DEFAULT_ENERGY_ALPHA,
    DEFAULT_ENERGY_WINDOW,
    DEFAULT_STATE_CONFIRM,
    FilterConfig,
    SampleFilter,
)
from radar_scope.models import STATE_NONE, Sample  # noqa: E402

TEXT_LOG = _REPO_ROOT / "docs" / "logs" / "ld2410_test_20261231.txt"


def _sample(ts=1000, state=3, moving_cm=100, moving_energy=100,
            static_cm=80, static_energy=100, detect_cm=90, raw_hex="F4 F3"):
    return Sample(ts, state, moving_cm, moving_energy, static_cm,
                  static_energy, detect_cm, raw_hex)


def _mad(samples, attr):
    values = [getattr(s, attr) for s in samples]
    return sum(abs(values[i + 1] - values[i]) for i in range(len(values) - 1)) / max(
        1, len(values) - 1
    )


def _max_jump(samples, attr):
    values = [getattr(s, attr) for s in samples]
    return max(abs(values[i + 1] - values[i]) for i in range(len(values) - 1))


class SampleFilterTests(unittest.TestCase):
    def test_defaults(self):
        cfg = FilterConfig()
        self.assertEqual(cfg.distance_window, DEFAULT_DISTANCE_WINDOW)
        self.assertEqual(cfg.energy_window, DEFAULT_ENERGY_WINDOW)
        self.assertEqual(cfg.energy_alpha, DEFAULT_ENERGY_ALPHA)
        self.assertEqual(cfg.state_confirm, DEFAULT_STATE_CONFIRM)
        self.assertEqual(SampleFilter().config, cfg)

    def test_config_validation(self):
        cfg = FilterConfig(distance_window=0, energy_window=-3, energy_alpha=9.0, state_confirm=0)
        self.assertEqual(cfg.distance_window, 1)
        self.assertEqual(cfg.energy_window, 1)
        self.assertEqual(cfg.energy_alpha, 1.0)
        self.assertEqual(cfg.state_confirm, 1)

    def test_median_removes_distance_spikes(self):
        f = SampleFilter()
        values = [150] * 6 + [500, 400] + [150] * 4
        outputs = [f.process(_sample(moving_cm=v, static_cm=v, detect_cm=v)).moving_cm
                   for v in values]
        # 窗口 5 的中值能完全吃掉 1~2 帧尖刺
        self.assertEqual(outputs[6], 150)
        self.assertEqual(outputs[7], 150)
        self.assertEqual(outputs[-1], 150)

    def test_output_is_bounded_and_int(self):
        f = SampleFilter()
        outs = [f.process(_sample(moving_cm=-5, static_cm=9999, detect_cm=-1,
                                  moving_energy=180, static_energy=-20)) for _ in range(8)]
        for s in outs:
            self.assertGreaterEqual(s.moving_cm, 0)
            self.assertGreaterEqual(s.static_cm, 0)
            self.assertGreaterEqual(s.detect_cm, 0)
            self.assertGreaterEqual(s.moving_energy, 0)
            self.assertLessEqual(s.moving_energy, 100)
            for attr in ("moving_cm", "moving_energy", "static_cm",
                         "static_energy", "detect_cm"):
                self.assertIsInstance(getattr(s, attr), int)

    def test_energy_ema_smooths_step(self):
        f = SampleFilter()
        # 高能量 6 帧后骤降为 0：中值窗口先压掉单帧跳变，EMA 随后缓慢衰减
        for _ in range(6):
            f.process(_sample(moving_energy=100, static_energy=100))
        out = [f.process(_sample(moving_energy=0, static_energy=0)) for _ in range(15)]
        energies = [s.moving_energy for s in out]
        self.assertTrue(all(0 <= e <= 100 for e in energies))
        self.assertEqual(energies[0], 100)   # 单帧 0 被中值窗口剔除
        self.assertLess(energies[2], 100)    # 连续 0 进入中值后开始下降
        self.assertGreater(energies[2], 0)    # 但不会一下归零
        self.assertTrue(all(energies[i + 1] <= energies[i] for i in range(len(energies) - 1)))
        self.assertEqual(energies[-1], 0)

    def test_state_debounce_requires_sustained_change(self):
        f = SampleFilter()
        states = [0, 1, 0, 0, 2, 2, 2, 2]
        outputs = [f.process(_sample(state=st)).state for st in states]
        self.assertEqual(outputs, [0, 0, 0, 0, 0, 0, 2, 2])

    def test_state_confirm_one_switches_immediately(self):
        f = SampleFilter(FilterConfig(state_confirm=1))
        outputs = [f.process(_sample(state=st)).state for st in (0, 1, 0)]
        self.assertEqual(outputs, [0, 1, 0])

    def test_preserves_timestamp_raw_hex_and_rel_ms(self):
        f = SampleFilter()
        src = _sample(ts=123456, moving_cm=77, raw_hex="F4 F3 F2 F1 0D")
        src.rel_ms = 500
        before = (src.moving_cm, src.state)
        out = f.process(src)
        self.assertEqual(out.timestamp_ms, 123456)
        self.assertEqual(out.raw_hex, "F4 F3 F2 F1 0D")
        self.assertEqual(out.rel_ms, 500)
        # 不修改入参
        self.assertEqual((src.moving_cm, src.state), before)
        f.reset()
        first = f.process(_sample(state=STATE_NONE, moving_cm=0))
        self.assertEqual(first.state, STATE_NONE)
        self.assertEqual(first.moving_cm, 0)

    def test_real_log_denoise_metrics(self):
        raw = recorder.import_text_log(TEXT_LOG)
        self.assertEqual(len(raw), 123)
        f = SampleFilter()
        filtered = [f.process(s) for s in raw]

        raw_moving_mad = _mad(raw, "moving_cm")
        filt_moving_mad = _mad(filtered, "moving_cm")
        raw_static_mad = _mad(raw, "static_cm")
        filt_static_mad = _mad(filtered, "static_cm")
        raw_detect_mad = _mad(raw, "detect_cm")
        filt_detect_mad = _mad(filtered, "detect_cm")
        raw_energy_mad = _mad(raw, "moving_energy")
        filt_energy_mad = _mad(filtered, "moving_energy")

        # 实测（docs/logs/ld2410_test_20261231.txt）：距离/能量/状态的抖动均明显下降
        self.assertLess(filt_moving_mad, raw_moving_mad * 0.6)
        self.assertLess(filt_static_mad, raw_static_mad * 0.6)
        self.assertLess(filt_detect_mad, raw_detect_mad * 0.85)
        self.assertLess(filt_energy_mad, raw_energy_mad * 0.5)
        self.assertLess(_max_jump(filtered, "moving_cm"), _max_jump(raw, "moving_cm"))

        raw_changes = sum(raw[i].state != raw[i - 1].state for i in range(1, len(raw)))
        filt_changes = sum(filtered[i].state != filtered[i - 1].state
                           for i in range(1, len(filtered)))
        self.assertLess(filt_changes, raw_changes)


class MainWindowFilterIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            raise unittest.SkipTest("需要 QApplication；请单独运行本测试模块")
        from radar_scope.main_window import MainWindow

        cls.app = app
        cls.MainWindow = MainWindow

    def test_toggle_switches_filtered_display_but_keeps_raw_frame_table(self):
        win = self.MainWindow(auto_start=False)
        self.addCleanup(win.close)
        self.assertFalse(win._filter_enabled)
        self.assertFalse(win.app_bar.filter_btn.isChecked())

        # 先喂 5 帧稳定数据，再喂一个尖刺帧
        for i in range(5):
            win.on_sample(_sample(ts=1000 + i * 100, moving_cm=150, static_cm=150))
        spike = _sample(ts=1600, moving_cm=500, static_cm=500)
        win.on_sample(spike)
        # 默认关闭降噪：帧表最后一行是原始值
        self.assertEqual(win.frame_table.sample_at(win.frame_table.row_count() - 1).moving_cm, 500)

        win.app_bar.filter_btn.setChecked(True)
        self.assertTrue(win._filter_enabled)
        # 切换后降噪器重置，先喂 5 帧稳定 150，再测尖刺
        for _ in range(5):
            win._process_sample(_sample(moving_cm=150, static_cm=150))
        filtered = win._process_sample(_sample(moving_cm=500))
        self.assertEqual(filtered.moving_cm, 150)
        win.on_sample(_sample(ts=1700, moving_cm=500))
        self.assertEqual(win.frame_table.sample_at(win.frame_table.row_count() - 1).moving_cm, 500)

        # 关闭降噪恢复原始直通
        win.app_bar.filter_btn.setChecked(False)
        self.assertFalse(win._filter_enabled)
        passthrough = _sample(moving_cm=500)
        self.assertIs(win._process_sample(passthrough), passthrough)


if __name__ == "__main__":
    unittest.main()
