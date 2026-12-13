import pathlib
import tempfile
import unittest
from unittest.mock import Mock, patch
import zipfile

from app import updater


class UpdaterTests(unittest.TestCase):
    def test_reuses_asset_only_for_same_release(self):
        u = updater.Updater()
        tag = "v99.0.0"
        asset = {"name": "QuotaBoard.exe", "size": 3000000, "digest": "sha256:" + "a"*64,
                 "browser_download_url": f"{updater.REPO_URL}/releases/download/{tag}/QuotaBoard.exe"}
        with patch.object(u, "_fetch_latest_via_web", return_value={"tag_name": tag}) as web, \
             patch.object(u, "_fetch_latest_via_api", return_value={"tag_name": tag, "assets": [asset]}) as api, \
             patch.object(updater.time, "monotonic", return_value=100) as now:
            for _ in range(8):
                self.assertEqual(u.check()["asset_name"], "QuotaBoard.exe")
            self.assertEqual(web.call_count, 1)
            now.return_value = 145
            self.assertTrue(u.check()["available"])
            self.assertEqual(api.call_count, 1)
            now.return_value = 190
            web.return_value = api.return_value = {"tag_name": "v99.0.1"}
            self.assertEqual(u.check()["asset_name"], "")
            self.assertEqual(api.call_count, 2)

    def test_honors_rate_limit(self):
        u = updater.Updater()
        response = Mock(status_code=429, headers={"Retry-After": "300"})
        with patch.object(u, "_fetch_latest_via_web", return_value={"tag_name": "v99.0.0"}), \
             patch.object(updater.requests, "get", return_value=response) as get, \
             patch.object(updater.time, "monotonic", return_value=100) as now:
            self.assertIn("GitHub API", u.check()["error"])
            now.return_value = 399
            self.assertEqual(u.check()["stage"], "error")
            self.assertEqual(get.call_count, 1)
            now.return_value = 401
            u.check()
            self.assertEqual(get.call_count, 2)

    @unittest.skipUnless(hasattr(updater.subprocess, "CREATE_NO_WINDOW"), "Windows only")
    def test_helper_executes_script_before_exit(self):
        u = updater.Updater()
        with tempfile.TemporaryDirectory() as temp, \
             patch.object(updater.sys, "executable", str(pathlib.Path(temp) / "QuotaBoard.exe")), \
             patch.object(updater.config, "DATA", pathlib.Path(temp)), \
             patch.object(updater, "restrict"), patch.object(updater, "verify_signature"), \
             patch.object(updater, "_asset_response") as fetch, \
             patch.object(updater, "_build_updater_ps1", return_value='exit 17'):
            blob = b"MZ" + bytes(1000000)
            fetch.return_value.__enter__.return_value.iter_content.return_value = [blob]
            u._run_install("https://example.test/v2.0.0/QuotaBoard.exe", "QuotaBoard.exe",
                           "sha256:" + updater.hashlib.sha256(blob).hexdigest(), len(blob))
            self.assertIn("退出码 17", u.status()["error"])

    def test_version_comparison(self):
        self.assertTrue(updater.is_newer("v1.1.4", "1.1.3"))
        self.assertTrue(updater.is_newer("1.2.0", "1.1.3"))
        self.assertTrue(updater.is_newer("2.0", "1.9.9"))
        self.assertFalse(updater.is_newer("v1.1.3", "1.1.3"))
        self.assertFalse(updater.is_newer("1.1.2", "1.1.3"))
        self.assertFalse(updater.is_newer("", "1.1.3"))

    def test_extract_executable_validates_pe_header_and_size(self):
        with tempfile.TemporaryDirectory() as td:
            d = pathlib.Path(td)
            good_zip = d / "good.zip"
            with zipfile.ZipFile(good_zip, "w") as zf:
                zf.writestr("QuotaBoard.exe", b"MZ" + b"\x00" * 1_100_000)
            stage1 = d / "stage"
            stage1.mkdir()
            out = updater._extract_executable(good_zip, stage1)
            self.assertTrue(out.is_file())
            self.assertEqual(out.read_bytes()[:2], b"MZ")

            bad_zip = d / "bad.zip"
            with zipfile.ZipFile(bad_zip, "w") as zf:
                zf.writestr("QuotaBoard.exe", b"<html>not an exe</html>")
            stage2 = d / "stage2"
            stage2.mkdir()
            with self.assertRaises(RuntimeError):
                updater._extract_executable(bad_zip, stage2)

    def test_up_to_date_check_uses_web_without_hitting_api(self):
        called_urls = []

        class FakeResp:
            def __init__(self, status_code, url, text):
                self.status_code = status_code
                self.url = url
                self.text = text

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError(f"HTTP {self.status_code}")

        def fake_get(url, **kwargs):
            called_urls.append(url)
            if "api.github.com" in url:
                raise AssertionError("Should not call api.github.com when web succeeds")
            if url.endswith("/releases/latest"):
                return FakeResp(
                    200,
                    f"https://github.com/Panbot0/QuotaBoard/releases/tag/v{updater.VERSION}",
                    '<div class="markdown-body"><p>New release</p></div>',
                )
            return FakeResp(404, url, "")

        orig_get = updater.requests.get
        updater.requests.get = fake_get
        try:
            u = updater.Updater()
            st = u.check()
        finally:
            updater.requests.get = orig_get

        self.assertFalse(st["available"])
        self.assertEqual(st["latest"], updater.VERSION)
        self.assertEqual(st["error"], "")
        self.assertEqual(st["asset_name"], "")
        self.assertEqual(called_urls, [updater.WEB_LATEST])


if __name__ == "__main__":
    unittest.main()
