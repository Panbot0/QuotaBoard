"""开机自启脚本必须是能运行的 VBScript。不依赖 Windows。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import autostart_command, autostart_path, autostart_vbs, set_autostart


def parse_run_argument(line: str):
    """按 VBScript 规则解析 s.Run 的第一个字符串。没闭合就返回 None。"""
    prefix = "s.Run "
    if not line.startswith(prefix) or not line[len(prefix):].startswith('"'):
        return None
    rest = line[len(prefix) + 1:]
    out = []
    i = 0
    while i < len(rest):
        ch = rest[i]
        if ch == '"':
            if i + 1 < len(rest) and rest[i + 1] == '"':
                out.append('"')
                i += 2
                continue
            return "".join(out), rest[i + 1:]
        out.append(ch)
        i += 1
    return None


class AutostartVbsTest(unittest.TestCase):
    def setUp(self):
        self._frozen = getattr(sys, "frozen", False)
        self._exe = sys.executable

    def tearDown(self):
        sys.frozen = self._frozen
        sys.executable = self._exe

    def _assert_closed(self, expected: str):
        text = autostart_vbs()
        lines = text.split("\r\n")
        self.assertEqual(lines[0], 'Set s = CreateObject("WScript.Shell")')
        parsed = parse_run_argument(lines[1])
        self.assertIsNotNone(parsed, text)
        command, tail = parsed
        self.assertEqual(command, expected)
        self.assertEqual(tail, ", 0, False")
        self.assertNotIn("--background, 0, False", text)

    def test_frozen_official_path(self):
        sys.frozen = True
        sys.executable = r"I:\Openbot\QuotaBoard\QuotaBoard.exe"
        self._assert_closed(r'"I:\Openbot\QuotaBoard\QuotaBoard.exe" --background')

    def test_frozen_path_with_spaces(self):
        sys.frozen = True
        sys.executable = r"C:\Program Files\QuotaBoard\QuotaBoard.exe"
        self._assert_closed(r'"C:\Program Files\QuotaBoard\QuotaBoard.exe" --background')

    def test_source_tree_uses_pythonw_and_main(self):
        sys.frozen = False
        sys.executable = r"C:\Python311\python.exe"
        script = str(Path(__file__).resolve().parents[1] / "main.py")
        self._assert_closed(f'"C:\\Python311\\pythonw.exe" "{script}" --background')
        self.assertIn("--background", autostart_command())

    def test_written_file_matches_script(self):
        sys.frozen = True
        sys.executable = r"I:\Openbot\QuotaBoard\QuotaBoard.exe"
        with tempfile.TemporaryDirectory() as tmp:
            old = os.environ.get("APPDATA")
            os.environ["APPDATA"] = tmp
            try:
                set_autostart(True)
                path = autostart_path()
                self.assertEqual(path.read_bytes(), autostart_vbs().encode("utf-8"))
                self.assertIn(b'--background", 0, False', path.read_bytes())
                set_autostart(True)  # 内容相同则不再改写
                self.assertEqual(path.read_bytes(), autostart_vbs().encode("utf-8"))
                set_autostart(False)
                self.assertFalse(path.exists())
            finally:
                if old is None:
                    os.environ.pop("APPDATA", None)
                else:
                    os.environ["APPDATA"] = old


if __name__ == "__main__":
    unittest.main()
