import unittest
from unittest.mock import patch

from app.main import _dashboard_size
from app.motion import frame_period
from app.widget import DesktopWidget, _dock_layout, _magnify, render_balance_card, ZOOM


class DockMotionTests(unittest.TestCase):
    def test_display_change_updates_motion_and_zoom_bounds(self):
        dock = DesktopWidget()
        with patch("app.widget.primary_display") as display, patch("app.widget.display_period") as period:
            for width, height, dpi, hz in [(1024, 768, 96, 30), (1366, 768, 144, 60),
                                           (1920, 1080, 192, 75), (2560, 1440, 120, 120),
                                           (3840, 2160, 144, 144), (3440, 1440, 120, 165),
                                           (1080, 1920, 120, 240), (5120, 2880, 240, 480)]:
                work = (0, 0, width-48, height-48)
                display.return_value = width, height, dpi, work
                period.return_value = frame_period(hz)
                self.assertEqual(dock._metrics(), display.return_value)
                self.assertAlmostEqual(dock.period, 1 / hz)
                w, h, min_w, min_h = _dashboard_size(dpi, work)
                self.assertTrue(min_w <= w <= min(1000, work[2]*96/dpi))
                self.assertTrue(min_h <= h <= min(880, work[3]*96/dpi))
                for count in (1, 8, 16, 24):
                    dock._fit_icons(count)
                    self.assertGreaterEqual(dock.width - 2*dock._margin, dock.size * ZOOM)
                    self.assertLessEqual((count+1)*(dock.size+dock.gap), work[3])
        self.assertEqual(frame_period(1), 1 / 60)
        self.assertEqual(frame_period(0), 1 / 60)

    @patch("app.widget.logo_image", return_value=None)
    def test_balance_visible_at_different_scales(self, _):
        for size in (24, 41, 46, 69, 92, 138):
            image = render_balance_card(size, {"amount": 13.31}).convert("L")
            digits = image.point(lambda v: 255 if v > 110 else 0).getbbox()
            self.assertIsNotNone(digits)
            self.assertGreaterEqual(digits[1], size*.35)
            self.assertLess(digits[3], size*.95)

    def test_expanded_edge_stays_active_between_icons(self):
        dock = DesktopWidget()
        dock.items = ["a", "b"]
        dock._hover = 0
        dock.visible = True
        dock._margin = 5
        dock._bounds = [(0, 60), (67, 60)]
        dock._rect = lambda: (100, 0, 84, 130)
        with patch("app.widget.ctypes") as api:
            api.windll.user32.WindowFromPoint.return_value = 0
            self.assertIsNotNone(dock._hit(101, 63))
            self.assertIsNone(dock._hit(99, 63))
            dock._hover = None
            self.assertIsNone(dock._hit(101, 63))

    def test_rest_and_peak(self):
        rest = _magnify(7, None, 46, 53)
        self.assertEqual(list(_dock_layout(46, 7, 23, 424, rest)),
                         [(26 + i * 53, 46) for i in range(7)])
        growth = _magnify(7, 3, 46, 53)
        bounds = list(_dock_layout(46, 7, 23, 424, growth))
        self.assertEqual(bounds[3][1], 73)
        self.assertGreater(bounds[2][1], 46)
        self.assertLess(bounds[0][0], 26)
        self.assertGreater(bounds[-1][0], 344)

    def test_sweep_and_reverse_at_screen_edges(self):
        for size, gap in [(41, 6), (46, 7), (92, 14)]:
            for inset, room in [(0, size), (size, size), (0, 5), (0, 0)]:
                height = 8 * (size + gap) + room
                growth = [0.] * 8
                for step in [*range(71), 0, 70, 30, *reversed(range(71))]:
                    goal = _magnify(8, step / 10, size, room)
                    growth = [a + .3 * (b - a) for a, b in zip(growth, goal)]
                    bottom = -gap
                    for y, width in _dock_layout(size, gap, inset, height, growth):
                        self.assertGreaterEqual(y, 0)
                        self.assertGreaterEqual(y - bottom, gap - 1)
                        bottom = y + width
                    self.assertLessEqual(bottom, height)
