import os
import sys
import time
import unittest
from pathlib import Path

_HOST_DIR = Path(__file__).resolve().parents[1]
_REPO_ROOT = Path(__file__).resolve().parents[3]
for _p in (str(_HOST_DIR), str(_REPO_ROOT / "tools")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# 在测试模块导入阶段就创建 QApplication（offscreen），避免其他测试模块先建 QCoreApplication；
# 这样整套 discover 与单独运行 test_range_space_integration.py 都能覆盖 MainWindow 集成。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from radar_scope.models import STATE_BOTH, STATE_NONE, Sample  # noqa: E402


def _sample(**overrides) -> Sample:
    data = {
        "timestamp_ms": int(time.time() * 1000),
        "state": STATE_BOTH,
        "moving_cm": 130,
        "moving_energy": 80,
        "static_cm": 90,
        "static_energy": 60,
        "detect_cm": 130,
    }
    data.update(overrides)
    return Sample(**data)


class RangeSpaceIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            raise unittest.SkipTest("需要 QApplication；请单独运行本测试模块")
        from radar_scope.main_window import MainWindow
        from radar_scope.widgets.range_space_view import RangeSpaceView

        cls.app = app
        cls.MainWindow = MainWindow
        cls.RangeSpaceView = RangeSpaceView

    def _make_window(self):
        win = self.MainWindow(auto_start=False)
        self.addCleanup(win.close)
        return win

    def test_main_window_hosts_range_space_view_and_accepts_sample(self):
        win = self._make_window()
        self.assertTrue(hasattr(win, "range_space_view"))
        self.assertIsInstance(win.range_space_view, self.RangeSpaceView)

        win.on_sample(_sample())
        self.app.processEvents()
        self.assertIsInstance(win.range_space_view, self.RangeSpaceView)

    def test_clear_resets_range_space_view_without_error(self):
        win = self._make_window()
        win.on_sample(_sample())
        win._reset_data_views()
        self.app.processEvents()
        # 清空后视图仍可用并继续接收样本
        win.on_sample(_sample(state=STATE_NONE, moving_cm=0, moving_energy=0,
                              static_cm=0, static_energy=0, detect_cm=0))
        self.app.processEvents()
        self.assertIsInstance(win.range_space_view, self.RangeSpaceView)

    def test_theme_switch_refreshes_range_space_view(self):
        win = self._make_window()
        win.on_sample(_sample())
        calls = []
        view = win.range_space_view
        original_set_palette = view.set_palette
        view.set_palette = lambda palette: (calls.append(dict(palette)), original_set_palette(palette))
        initial_theme = win._theme_manager.theme_name
        try:
            toggled = win.toggle_theme()
            self.assertNotEqual(toggled, initial_theme)
            self.app.processEvents()
            self.assertTrue(calls)
            self.assertEqual(calls[-1].get("bg"), win._palette.get("bg"))
        finally:
            if win._theme_manager.theme_name != initial_theme:
                win.toggle_theme()
        win.on_sample(_sample())
        self.app.processEvents()
        self.assertIsInstance(win.range_space_view, self.RangeSpaceView)


if __name__ == "__main__":
    unittest.main()
