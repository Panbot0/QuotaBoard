"""开机自启 vbs 必须是可编译的 VBScript。1.0.0 少了结束引号。"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app.autostart import (  # noqa: E402
    autostart_argv,
    render_autostart_vbs,
    set_autostart,
)
from app.version import VERSION  # noqa: E402

OWNER_EXE = r"I:\Openbot\quota-board\QuotaBoard.exe"


def decode_run_command(text: str) -> str:
    """取出 s.Run 的第一个参数。字符串没关上时直接失败。"""
    lines = text.split("\r\n")
    if lines and lines[-1] == "":
        lines = lines[:-1]
    if len(lines) != 2:
        raise AssertionError(lines)
    if lines[0] != 'Set s = CreateObject("WScript.Shell")':
        raise AssertionError(lines[0])
    line = lines[1]
    prefix = "s.Run "
    suffix = ", 0, False"
    if not (line.startswith(prefix) and line.endswith(suffix)):
        raise AssertionError(line)
    literal = line[len(prefix):-len(suffix)]
    if len(literal) < 2 or literal[0] != '"' or literal[-1] != '"':
        raise AssertionError(f"unterminated VBS string: {literal!r}")
    body = literal[1:-1]
    if body.count('"') % 2:
        raise AssertionError(f"unbalanced quotes: {body!r}")
    return body.replace('""', '"')


class AutostartVbsTest(unittest.TestCase):
    def test_legacy_1_0_0_script_is_invalid(self) -> None:
        # 1.0.0 对 I:\Openbot\quota-board\QuotaBoard.exe 实际写出的内容。
        legacy = (
            'Set s = CreateObject("WScript.Shell")\r\n'
            's.Run """' + OWNER_EXE + '"" --background, 0, False\r\n'
        )
        with self.assertRaises(AssertionError):
            decode_run_command(legacy)

    def test_owner_checkout_command_is_quoted_and_closed(self) -> None:
        text = render_autostart_vbs([OWNER_EXE, "--background"])
        self.assertEqual(decode_run_command(text), f'"{OWNER_EXE}" --background')
        self.assertIn('--background", 0, False', text)

    def test_spaces_and_comma_stay_inside_the_command_string(self) -> None:
        exe = r"C:\Program Files\Quota, Board\QuotaBoard.exe"
        text = render_autostart_vbs([exe, "--background"])
        self.assertEqual(decode_run_command(text), f'"{exe}" --background')

    def test_source_launch_quotes_pythonw_and_script(self) -> None:
        pyw = r"C:\Python311\pythonw.exe"
        script = r"I:\Openbot\quota-board\main.py"
        text = render_autostart_vbs([pyw, script, "--background"])
        self.assertEqual(
            decode_run_command(text),
            f'"{pyw}" "{script}" --background',
        )

    def test_quote_inside_path_is_escaped_for_the_command_line(self) -> None:
        exe = 'C:\\quo"te\\QuotaBoard.exe'
        text = render_autostart_vbs([exe, "--background"])
        self.assertEqual(
            decode_run_command(text),
            '"C:\\quo\\"te\\QuotaBoard.exe" --background',
        )

    def test_set_autostart_writes_crlf_and_removes_the_file(self) -> None:
        old_appdata = os.environ.get("APPDATA")
        old_frozen = getattr(sys, "frozen", None)
        old_exe = sys.executable
        try:
            with tempfile.TemporaryDirectory() as tmp:
                os.environ["APPDATA"] = tmp
                sys.frozen = True
                sys.executable = OWNER_EXE
                set_autostart(True)
                path = (
                    Path(tmp)
                    / "Microsoft/Windows/Start Menu/Programs/Startup/QuotaBoard.vbs"
                )
                raw = path.read_bytes()
                self.assertTrue(raw.endswith(b"\r\n"))
                self.assertNotIn(b"\r\r\n", raw)
                self.assertEqual(
                    decode_run_command(raw.decode("utf-8")),
                    f'"{OWNER_EXE}" --background',
                )
                set_autostart(True)
                self.assertEqual(path.read_bytes(), raw)
                set_autostart(False)
                self.assertFalse(path.exists())
        finally:
            if old_appdata is None:
                os.environ.pop("APPDATA", None)
            else:
                os.environ["APPDATA"] = old_appdata
            if old_frozen is None:
                if hasattr(sys, "frozen"):
                    delattr(sys, "frozen")
            else:
                sys.frozen = old_frozen
            sys.executable = old_exe

    def test_frozen_argv_is_the_exe(self) -> None:
        old_frozen = getattr(sys, "frozen", None)
        old_exe = sys.executable
        try:
            sys.frozen = True
            sys.executable = OWNER_EXE
            self.assertEqual(autostart_argv(), [OWNER_EXE, "--background"])
        finally:
            if old_frozen is None:
                if hasattr(sys, "frozen"):
                    delattr(sys, "frozen")
            else:
                sys.frozen = old_frozen
            sys.executable = old_exe


class VersionTest(unittest.TestCase):
    def test_version_is_1_0_1(self) -> None:
        self.assertEqual(VERSION, "1.0.1")
        html = (ROOT / "app" / "web" / "index.html").read_text(encoding="utf-8")
        self.assertIn("额度看板 1.0.1", html)
        self.assertIn(">1.0.1<", html)
        self.assertNotIn("1.0.0", html)
        info = (ROOT / "file_version_info.txt").read_text(encoding="utf-8")
        self.assertIn("filevers=(1, 0, 1, 0)", info)
        self.assertIn("prodvers=(1, 0, 1, 0)", info)
        self.assertIn("FileVersion', '1.0.1'", info)
        self.assertIn("ProductVersion', '1.0.1'", info)
        self.assertNotIn("1.0.0", info)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn("QuotaBoard-release-1.0.1_windows_x64.zip", readme)
        self.assertIn("版本 1.0.1", readme)
        self.assertIn("Version 1.0.1", readme)
        self.assertNotIn("1.0.0", readme)


if __name__ == "__main__":
    unittest.main()
