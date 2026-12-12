import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import config, server, widget


class WidgetThemeTests(unittest.TestCase):
    def test_theme_persistence(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(config, "CONFIG_PATH", Path(folder)/"test.json"):
            config.update(lambda cfg: cfg.update(widget={"enabled": True, "y": 84}))
            self.assertEqual(server.settings()["widget"]["theme"], "classic")
            for theme in widget.THEMES:
                server.set_settings(server.SettingsBody(widget_theme=theme))
                self.assertEqual(server.settings()["widget"], {"enabled": True, "y": 84, "theme": theme})
            with self.assertRaises(ValueError):
                server.SettingsBody(widget_theme="unsupported")

    def test_theme_renders_at_rest_and_zoom(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(config, "DATA", Path(folder)):
            for size in (41, 46, 73, 109, 146):
                for provider in ("codex", "deepseek"):
                    frames = set()
                    for theme in widget.THEMES:
                        windows = (None, None) if provider == "deepseek" else ({"used": 85}, {"used": 10})
                        frame = widget.render_icon(size, provider, *windows, balance={"amount":13.31}, theme=theme)
                        self.assertEqual(frame.size, (size, size))
                        frames.add(frame.tobytes())
                    self.assertEqual(len(frames), 3)
