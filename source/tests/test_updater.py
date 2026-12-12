import pathlib
import tempfile
import unittest
import zipfile

from app import updater


class UpdaterTests(unittest.TestCase):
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
