import math
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

_HOST_DIR = Path(__file__).resolve().parents[1]
if str(_HOST_DIR) not in sys.path:
    sys.path.insert(0, str(_HOST_DIR))

# 在测试模块导入阶段就创建 QApplication（offscreen），与 tests/ 其他 UI 测试一致。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtGui import QPixmap  # noqa: E402
from PyQt5.QtWidgets import QApplication, QSizePolicy  # noqa: E402

_APP = QApplication.instance() or QApplication([])

from radar_scope.models import (  # noqa: E402
    STATE_BOTH,
    STATE_MOVING,
    STATE_NONE,
    STATE_STATIC,
    Sample,
)
from radar_scope.theme import PALETTES  # noqa: E402
from radar_scope.widgets.range_space_geometry import (  # noqa: E402
    FOV_HALF_DEG,
    GATE_COUNT,
    GATE_WIDTH_CM,
    MAX_RANGE_CM,
    MIN_RANGE_CM,
    gate_radius_px,
    polar_to_xy,
    sector_polygon,
)
from radar_scope.widgets.range_space_view import RangeSpaceView  # noqa: E402


def _sample(state=STATE_BOTH, moving_cm=130, moving_energy=80,
            static_cm=90, static_energy=60, detect_cm=130):
    return Sample(
        timestamp_ms=1_700_000_000_000,
        state=state,
        moving_cm=moving_cm,
        moving_energy=moving_energy,
        static_cm=static_cm,
        static_energy=static_energy,
        detect_cm=detect_cm,
        raw_hex="F4 F3 F2 F1 0D 00",
    )


class RangeSpaceGeometryTests(unittest.TestCase):
    def test_constants(self):
        self.assertEqual(MAX_RANGE_CM, 600.0)
        self.assertEqual(MIN_RANGE_CM, 75.0)
        self.assertEqual(FOV_HALF_DEG, 60.0)
        self.assertEqual(GATE_WIDTH_CM, 75.0)
        self.assertEqual(GATE_COUNT, 8)

    def test_polar_to_xy_origin_and_zero_distance(self):
        self.assertEqual(polar_to_xy(0.0, 0.0, 100.0, 200.0, 50.0), (100.0, 200.0))
        self.assertEqual(polar_to_xy(37.0, 0.0, 100.0, 200.0, 50.0), (100.0, 200.0))

    def test_polar_to_xy_zero_degrees_points_up(self):
        x, y = polar_to_xy(0.0, 600.0, 100.0, 200.0, 50.0)
        self.assertAlmostEqual(x, 100.0, places=6)
        self.assertAlmostEqual(y, 150.0, places=6)

    def test_polar_to_xy_positive_angle_goes_right(self):
        xr, _ = polar_to_xy(90.0, 600.0, 100.0, 200.0, 50.0)
        xl, _ = polar_to_xy(-90.0, 600.0, 100.0, 200.0, 50.0)
        self.assertAlmostEqual(xr, 150.0, places=6)
        self.assertAlmostEqual(xl, 50.0, places=6)
        x_pos, _ = polar_to_xy(30.0, 600.0, 0.0, 0.0, 100.0)
        x_neg, _ = polar_to_xy(-30.0, 600.0, 0.0, 0.0, 100.0)
        self.assertGreater(x_pos, 0.0)
        self.assertLess(x_neg, 0.0)
        self.assertAlmostEqual(x_pos, -x_neg, places=6)

    def test_polar_to_xy_fov_boundaries_and_scaling(self):
        x, y = polar_to_xy(60.0, 600.0, 100.0, 200.0, 80.0)
        self.assertAlmostEqual(x, 100.0 + 80.0 * math.sin(math.radians(60.0)), places=6)
        self.assertAlmostEqual(y, 200.0 - 80.0 * math.cos(math.radians(60.0)), places=6)
        xm, ym = polar_to_xy(0.0, 300.0, 0.0, 0.0, 100.0, max_cm=600.0)
        self.assertAlmostEqual(xm, 0.0, places=6)
        self.assertAlmostEqual(ym, -50.0, places=6)
        # 自定义 max_cm
        xc, yc = polar_to_xy(0.0, 150.0, 0.0, 0.0, 100.0, max_cm=300.0)
        self.assertAlmostEqual(yc, -50.0, places=6)

    def test_polar_to_xy_clamps_distance(self):
        self.assertEqual(polar_to_xy(0.0, 9999.0, 10.0, 20.0, 40.0),
                         polar_to_xy(0.0, 600.0, 10.0, 20.0, 40.0))
        self.assertEqual(polar_to_xy(15.0, -50.0, 10.0, 20.0, 40.0), (10.0, 20.0))

    def test_sector_polygon_shape_and_boundaries(self):
        cx, cy, radius = 120.0, 180.0, 90.0
        poly = sector_polygon(-60.0, 60.0, 600.0, cx, cy, radius, steps=4)
        self.assertEqual(len(poly), 4 + 2)
        self.assertEqual(poly[0], (cx, cy))
        self.assertEqual(poly[1], polar_to_xy(-60.0, 600.0, cx, cy, radius))
        self.assertEqual(poly[-1], polar_to_xy(60.0, 600.0, cx, cy, radius))
        self.assertLess(poly[1][0], cx)
        self.assertGreater(poly[-1][0], cx)
        # 所有点位于原点上方
        self.assertTrue(all(y <= cy + 1e-9 for _x, y in poly))
        # 反向角度自动规范化
        self.assertEqual(
            sector_polygon(60.0, -60.0, 600.0, cx, cy, radius, steps=4),
            poly,
        )

    def test_sector_polygon_handles_zero_distance_and_steps(self):
        self.assertEqual(sector_polygon(-60.0, 60.0, 0.0, 5.0, 6.0, 40.0), [(5.0, 6.0)])
        poly = sector_polygon(-60.0, 60.0, 300.0, 0.0, 0.0, 100.0, steps=0)
        self.assertEqual(len(poly), 3)
        self.assertEqual(poly[0], (0.0, 0.0))
        self.assertEqual(poly[1], polar_to_xy(-60.0, 300.0, 0.0, 0.0, 100.0))
        self.assertEqual(poly[-1], polar_to_xy(60.0, 300.0, 0.0, 0.0, 100.0))

    def test_gate_radius_px_sequence(self):
        radius = 160.0
        radii = [gate_radius_px(i, radius) for i in range(GATE_COUNT)]
        self.assertAlmostEqual(radii[0], radius * 75.0 / 600.0, places=6)
        self.assertAlmostEqual(radii[-1], radius, places=6)
        self.assertTrue(all(b > a for a, b in zip(radii, radii[1:])))
        self.assertEqual(len(radii), 8)

    def test_gate_radius_px_clamps_and_custom_params(self):
        self.assertAlmostEqual(gate_radius_px(-3, 100.0), 100.0 * 75.0 / 600.0, places=6)
        self.assertAlmostEqual(gate_radius_px(99, 100.0), 100.0, places=6)
        self.assertEqual(gate_radius_px(0, 100.0, max_cm=0.0), 0.0)
        self.assertEqual(gate_radius_px(0, 0.0), 0.0)
        r = gate_radius_px(0, 90.0, max_cm=300.0, gate_width_cm=100.0)
        self.assertAlmostEqual(r, 30.0, places=6)


class RangeSpaceViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        app = QApplication.instance()
        if not isinstance(app, QApplication):
            raise unittest.SkipTest("需要 QApplication；请单独运行本测试模块")
        cls.app = app

    def _render(self, view, width=360, height=280):
        view.resize(width, height)
        pixmap = QPixmap(width, height)
        pixmap.fill()
        view.render(pixmap)
        return pixmap

    def test_initial_state_size_policy_and_timer(self):
        view = RangeSpaceView()
        self.addCleanup(view.deleteLater)
        self.assertGreaterEqual(view.minimumWidth(), 320)
        self.assertGreaterEqual(view.minimumHeight(), 240)
        self.assertEqual(view.sizePolicy().horizontalPolicy(), QSizePolicy.Expanding)
        self.assertEqual(view.sizePolicy().verticalPolicy(), QSizePolicy.Expanding)
        self.assertEqual(view._palette.get("bg"), PALETTES["dark"]["bg"])
        self.assertEqual(view._timer.interval(), 33)
        self.assertFalse(view._has_sample)
        self.assertFalse(view._timer.isActive())

    def test_timer_starts_on_show_and_stops_on_hide(self):
        view = RangeSpaceView()
        self.addCleanup(view.deleteLater)
        view.show()
        self.app.processEvents()
        self.assertTrue(view._timer.isActive())
        view.hide()
        self.app.processEvents()
        self.assertFalse(view._timer.isActive())

    def test_set_sample_for_all_states_renders_without_error(self):
        view = RangeSpaceView()
        self.addCleanup(view.deleteLater)
        cases = (
            _sample(state=STATE_MOVING, moving_cm=120, moving_energy=70,
                    static_cm=0, static_energy=0, detect_cm=120),
            _sample(state=STATE_STATIC, moving_cm=0, moving_energy=0,
                    static_cm=220, static_energy=55, detect_cm=220),
            _sample(state=STATE_BOTH),
            _sample(state=STATE_NONE, moving_cm=0, moving_energy=0,
                    static_cm=0, static_energy=0, detect_cm=0),
            _sample(state=STATE_BOTH, moving_cm=900, moving_energy=100,
                    static_cm=10, static_energy=90, detect_cm=900),
        )
        for sample in cases:
            view.set_sample(sample)
            self.assertEqual(view._state, sample.state)
            self.assertEqual(view._moving_cm, sample.moving_cm)
            self.assertEqual(view._detect_cm, sample.detect_cm)
            pixmap = self._render(view)
            self.assertIsInstance(pixmap, QPixmap)

    def test_clear_resets_and_renders(self):
        view = RangeSpaceView()
        self.addCleanup(view.deleteLater)
        view.set_sample(_sample())
        view.clear()
        self.assertFalse(view._has_sample)
        self.assertEqual(view._state, STATE_NONE)
        self.assertEqual(view._moving_cm, 0)
        self.assertEqual(view._moving_energy, 0)
        self.assertEqual(view._static_cm, 0)
        self.assertEqual(view._static_energy, 0)
        self.assertEqual(view._detect_cm, 0)
        self._render(view)

    def test_empty_and_malformed_samples_do_not_crash(self):
        view = RangeSpaceView()
        self.addCleanup(view.deleteLater)
        empty = Sample(0, STATE_NONE, 0, 0, 0, 0, 0)
        view.set_sample(empty)
        self._render(view)
        view.set_sample(None)
        self._render(view)
        odd = SimpleNamespace(state=None, moving_cm="bad", moving_energy=None,
                              static_cm=-40, static_energy="12", detect_cm=float("nan"))
        view.set_sample(odd)
        self.assertEqual(view._state, 0)
        self.assertEqual(view._moving_cm, 0)
        self.assertEqual(view._static_cm, 0)
        self._render(view)

    def test_set_palette_deep_and_light(self):
        view = RangeSpaceView(PALETTES["dark"])
        self.addCleanup(view.deleteLater)
        for palette in (PALETTES["light"], PALETTES["dark"], PALETTES["light"]):
            view.set_sample(_sample())
            view.set_palette(palette)
            self.assertEqual(view._palette.get("bg"), palette["bg"])
            self.assertEqual(view._palette.get("moving"), palette["moving"])
            self._render(view)

    def test_paint_survives_small_sizes(self):
        view = RangeSpaceView()
        self.addCleanup(view.deleteLater)
        view.set_sample(_sample())
        for width, height in ((80, 60), (320, 240), (640, 420), (20, 20)):
            pixmap = QPixmap(width, height)
            pixmap.fill()
            view.resize(width, height)
            view.render(pixmap)


if __name__ == "__main__":
    unittest.main()
