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
        with patch.object(u, "_latest_tag", return_value=tag) as web, \
             patch.object(u, "_manifest", return_value={"tag_name": tag, "assets": [asset]}) as api, \
             patch.object(updater.time, "monotonic", return_value=100) as now:
            for _ in range(8):
                self.assertEqual(u.check()["asset_name"], "QuotaBoard.exe")
            self.assertEqual(web.call_count, 1)
            now.return_value = 145
            self.assertTrue(u.check()["available"])
            self.assertEqual(api.call_count, 1)
            now.return_value = 190
            web.return_value = "v99.0.1"
            api.return_value = {"tag_name": "v99.0.1"}
            self.assertEqual(u.check()["asset_name"], "")
            self.assertEqual(api.call_count, 2)

    def test_honors_rate_limit(self):
        u = updater.Updater()
        response = Mock(status_code=429, headers={"Retry-After": "300"})
        with patch.object(u, "_latest_tag", side_effect=updater.requests.HTTPError(response=response)) as get, \
             patch.object(updater.time, "monotonic", return_value=100) as now:
            self.assertIn("GitHub", u.check()["error"])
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
        response = Mock(is_redirect=True, headers={"Location": f"{updater.REPO_URL}/releases/tag/v{updater.VERSION}"})
        with patch.object(updater.requests, "get") as get:
            get.return_value.__enter__.return_value = response
            state = updater.Updater().check()
        self.assertFalse(state["available"])
        self.assertEqual(state["error"], "")
        self.assertEqual(get.call_count, 1)
        self.assertEqual(get.call_args.args[0], updater.WEB_LATEST)

    def test_bad_manifest_never_offers_download(self):
        u = updater.Updater()
        with patch.object(u, "_latest_tag", return_value="v99.0.0"), patch.object(updater, "_asset_response") as fetch:
            fetch.return_value.__enter__.return_value.raw.read.return_value = (
                b'{"tag_name":"v99.0.0","manifest_signature":"00","assets":[]}')
            result = u.check()
        self.assertFalse(result["available"])
        self.assertEqual(result["asset_url"], "")
        self.assertIn("签名", result["error"])
        self.assertEqual(fetch.call_args.args[0], updater.REPO_URL + "/releases/download/v99.0.0/QuotaBoard.json")
