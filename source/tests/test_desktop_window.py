import argparse
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from app.main import _mark_update_ready, _wait_for_layout, _wait_for_paint


class DesktopWindowTests(unittest.TestCase):
    def test_tray_reopen_does_not_repeat_update_acknowledgement(self):
        with TemporaryDirectory() as tmp, patch("sys.executable", str(Path(tmp) / "QuotaBoard.exe")):
            marker = Path(tmp) / ".quotaboard-update-test" / "ready"
            args = argparse.Namespace(update_ready=marker)
            marker.parent.mkdir()
            _mark_update_ready(args)
            self.assertTrue(marker.is_file())
            marker.unlink()
            _mark_update_ready(args)
            self.assertFalse(marker.exists())

    def test_missing_update_stage_does_not_fail_window_open(self):
        with TemporaryDirectory() as tmp, patch("sys.executable", str(Path(tmp) / "QuotaBoard.exe")):
            marker = Path(tmp) / ".quotaboard-update-gone" / "ready"
            _mark_update_ready(argparse.Namespace(update_ready=marker))
            self.assertFalse(marker.parent.exists())

    @unittest.skipUnless(os.name == "nt", "Requires a Win32 window")
    def test_native_frame_survives_style_reset_without_title_bar(self):
        import ctypes
        from ctypes import wintypes
        from app.window_frame import GWL_STYLE, WINDOW_STYLE, install_frame

        user = ctypes.WinDLL("user32")
        user.CreateWindowExW.restype = wintypes.HWND
        handle = user.CreateWindowExW(0, "STATIC", "QuotaBoard test", 0,
                                      0, 0, 640, 480, None, None, None, None)
        self.assertTrue(handle)
        hwnd = wintypes.HWND(handle)
        try:
            install_frame(handle)
            user.SetWindowLongW(hwnd, GWL_STYLE, 0)
            user.SetWindowPos(hwnd, None, 0, 0, 640, 480, 0x0034)
            self.assertEqual(user.GetWindowLongW(hwnd, GWL_STYLE) & WINDOW_STYLE, WINDOW_STYLE)
            self.assertFalse(user.GetWindowLongW(hwnd, -20) & 0x0008)  # WS_EX_TOPMOST
            rect = wintypes.RECT()
            self.assertTrue(user.GetClientRect(hwnd, ctypes.byref(rect)))
            self.assertEqual((rect.right, rect.bottom), (640, 480))
        finally:
            user.DestroyWindow(hwnd)

    def test_ready_keeps_current_view(self):
        win = Mock()
        ready = threading.Event()
        ready.set()
        self.assertTrue(_wait_for_layout(win, ready, "local", 0))
        win.load_url.assert_not_called()

    def test_timeout_reloads_in_same_window_once(self):
        for recover in (False, True):
            with self.subTest(recover=recover):
                win = Mock()
                ready = threading.Event()
                if recover:
                    win.load_url.side_effect = lambda url: ready.set()
                with patch("webbrowser.open") as browser:
                    self.assertEqual(_wait_for_layout(win, ready, "local/#session=test", 0), recover)
                    win.load_url.assert_called_once()
                    self.assertRegex(win.load_url.call_args.args[0], r"^local/\?retry=\d+#session=test$")
                    browser.assert_not_called()

    def test_missing_frame_callback_does_not_block_reveal(self):
        for failure in (None, RuntimeError("unavailable")):
            with self.subTest(failure=failure):
                win = Mock()
                win.evaluate_js.side_effect = failure
                with patch("webbrowser.open") as browser:
                    _wait_for_paint(win, .1)
                    win.evaluate_js.assert_called_once()
                    browser.assert_not_called()
