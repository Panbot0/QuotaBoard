import asyncio
from contextlib import contextmanager
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from starlette.requests import Request
from starlette.responses import Response

from app import server, updater


class SecurityBoundaryTests(unittest.TestCase):
    def test_api_requires_session_header(self):
        async def downstream(request):
            return Response(status_code=204)

        def request(headers, path="/api/state"):
            scope = {"type": "http", "method": "GET", "path": path, "headers": headers}
            return asyncio.run(server.local_writes(Request(scope), downstream)).status_code

        self.assertEqual(request([]), 403)
        self.assertEqual(request([(b"x-quotaboard-session", b"incorrect")]), 403)
        self.assertEqual(request([(b"x-quotaboard-session", server.API_SESSION.encode())]), 204)
        self.assertEqual(request([], "/"), 204)

    def test_check_excludes_other_update_operations(self):
        u = updater.Updater()
        u._state.update(available=True, can_auto_install=True, stage="checking")
        with patch.object(u, "_fetch_latest_via_api", side_effect=AssertionError("duplicate check")):
            self.assertEqual(u.check()["stage"], "checking")
        with self.assertRaisesRegex(RuntimeError, "检查"):
            u.start_install()

    def test_release_without_digest_has_no_installable_asset(self):
        tag = "v99.0.0"
        name = "QuotaBoard-release-99.0.0_windows_x64.zip"
        data = {"tag_name": tag, "assets": [{"name": name,
                "browser_download_url": f"https://github.com/{updater.REPO}/releases/download/{tag}/{name}"}]}
        u = updater.Updater()
        with patch.object(u, "_fetch_latest_via_api", return_value=data), patch.object(
                u, "_fetch_latest_via_web", return_value=data):
            state = u.check()
        self.assertTrue(state["available"])
        self.assertEqual(state["asset_url"], "")

    def test_new_web_release_uses_api_asset_digest(self):
        tag = "v99.0.0"
        name = "QuotaBoard-release-99.0.0_windows_x64.zip"
        url = f"https://github.com/{updater.REPO}/releases/download/{tag}/{name}"
        asset = {"name": name, "browser_download_url": url, "size": 1, "digest": "sha256:" + "a"*64}
        u = updater.Updater()
        with patch.object(u, "_fetch_latest_via_web", return_value={"tag_name": tag, "assets": []}), \
                patch.object(u, "_fetch_latest_via_api", return_value={"tag_name": tag, "assets": [
                    dict(asset, browser_download_url=url.replace(updater.REPO, "other/project")), asset]}):
            state = u.check()
        self.assertEqual(state["asset_url"], url)
        self.assertEqual(state["asset_digest"], "sha256:" + "a"*64)

    def test_bad_checksum_never_replaces_executable(self):
        @contextmanager
        def download(url):
            class Response:
                def iter_content(self, chunk_size):
                    yield b"bad"
            yield Response()

        with tempfile.TemporaryDirectory() as sandbox:
            root = Path(sandbox)
            target = root / "QuotaBoard.exe"
            target.write_bytes(b"previous release")
            u = updater.Updater()
            with patch.object(updater.sys, "executable", str(target)), patch.object(
                    updater, "_asset_response", download):
                u._run_install("https://example.test/package.zip", "package.zip", "sha256:" + "a"*64, 3)
            self.assertEqual(u._state["stage"], "error")
            self.assertIn("SHA-256", u._state["error"])
            self.assertEqual(target.read_bytes(), b"previous release")

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell required")
    def test_startup_failure_restores_original_executable(self):
        with tempfile.TemporaryDirectory() as sandbox:
            # Match the updater's resolved executable path even with an 8.3 TEMP alias.
            root = Path(sandbox).resolve()
            stage = root / ".quotaboard-update-test"
            stage.mkdir()
            target = root / "test.exe"
            target.write_bytes(b"old executable fixture")
            new = stage / "next.exe"
            new.write_bytes(b"invalid replacement fixture")
            script = stage / "replace.ps1"
            script.write_text(updater._build_updater_ps1(), encoding="utf-8-sig")
            error = root / "error.txt"
            subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                            "Bypass", "-File", str(script), "-OldPid", "2147483647",
                            "-NewExe", str(new), "-TargetExe", str(target), "-StageDir", str(stage),
                            "-ErrorPath", str(error)], check=True, timeout=25)
            self.assertEqual(target.read_bytes(), b"old executable fixture")
            self.assertTrue(error.read_text(encoding="utf-8-sig").strip())
            self.assertFalse((stage / "ready").exists())
