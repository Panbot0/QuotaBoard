import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from app import config, privacy, secretbox, store, updater
from app.providers import grok_session


class PrivacyTests(unittest.TestCase):
    def test_direct_update(self):
        tag = "v9.8.7"
        base = "QuotaBoard-release-9.8.7_windows_x64"
        def asset(name):
            return dict(name=name, size=1100000, digest="sha256:" + "a"*64,
                        browser_download_url=f"{updater.REPO_URL}/releases/download/{tag}/{name}")
        direct = asset("QuotaBoard.exe")
        legacy = asset(base + ".zip")
        versioned = asset(base + ".exe")
        self.assertEqual(updater._verified_asset(tag, [legacy, versioned, direct]), direct)
        self.assertEqual(updater._verified_asset(tag, [legacy, versioned]), versioned)
        self.assertEqual(updater._verified_asset(tag, [legacy]), legacy)
        self.assertIsNone(updater._verified_asset(tag, [asset("other.exe")]))
        self.assertNotEqual(updater.signature_name("QuotaBoard.exe", "9.8.7"),
                            updater.signature_name("QuotaBoard.exe", "9.8.6"))
        p = self.root / "QuotaBoard.exe"
        p.write_bytes(b"MZ" + bytes(1100000))
        self.assertEqual(updater._extract_executable(p, self.root).stat().st_size, 1100002)
        p.write_bytes(b"not an executable")
        with self.assertRaises(RuntimeError):
            updater._extract_executable(p, self.root)

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(config, "DATA", self.root))
        self.enterContext(patch.object(config, "CONFIG_PATH", self.root / "config.json"))

    def test_invalid_vault_is_not_overwritten(self):
        path = self.root / "secrets.bin"
        box = secretbox.SecretBox(path)
        box.set("service", "first")
        box.set("service", "second")
        self.assertEqual(secretbox.SecretBox(path.with_suffix(".bin.bak")).get("service"), "first")
        path.write_bytes(b"bad")
        for vault in [box, secretbox.SecretBox(path)]:
            with self.assertRaises(OSError):
                vault.set("service", "other")
        self.assertEqual(path.read_bytes(), b"bad")

    def test_private_storage(self):
        config.CONFIG_PATH.write_text('{"accounts":[{"id":"demo","identity":"sample@example.test"}]}')
        old = self.root / "gemini_token.json"
        old.write_bytes(b"fixture")
        config.secure_storage()
        self.assertFalse(old.exists())
        self.assertEqual(secretbox.unprotect(old.with_suffix(".json.dpapi").read_bytes()[4:]), b"fixture")
        self.assertNotIn("sample@", config.CONFIG_PATH.read_text())
        self.assertEqual(config.load()["accounts"][0]["identity"], "sample@example.test")
        import win32security as sec
        acl = sec.GetFileSecurity(str(config.CONFIG_PATH),sec.DACL_SECURITY_INFORMATION).GetSecurityDescriptorDacl()
        self.assertEqual(acl.GetAceCount(), 3)

    def test_session_rotation_keeps_encryption(self):
        p = self.root / ".grok" / "auth.json"
        p.parent.mkdir()
        p.write_text('{"key":"sample-token"}')
        secretbox.seal_session(p)
        self.assertNotIn(b"sample-token",p.read_bytes())
        grok_session._atomic_write(p, {"key":"rotated-token"})
        self.assertNotIn(b"rotated-token",p.read_bytes())
        self.assertEqual(secretbox.read_session(p)["key"], "rotated-token")

    def test_history_migration(self):
        with patch.object(store, "DB", self.root / "history.db"), patch.object(store, "_conn", None):
            db = store._db()
            try:
                with db:
                    db.execute("INSERT INTO snapshots(provider,ts,ok,payload) VALUES('a',4102444800,1,'{}')")
                store.record({"windows":[{"label":"sample"}]}, "a")
                store.migrate_history()
                self.assertEqual(len(store.history("a")),2)
                self.assertTrue(all(x[0].startswith(secretbox.MAGIC) for x in db.execute("SELECT payload FROM snapshots")))
            finally:
                db.close()

    def test_cli_env_and_issuer(self):
        with patch.dict(os.environ, {"VOLC_SECRETKEY":"fixture", "DEEPSEEK_API_KEY":"fixture"}):
            self.assertNotIn("VOLC_SECRETKEY",privacy.cli_env())
            self.assertNotIn("DEEPSEEK_API_KEY",privacy.cli_env())
        with patch.object(grok_session,"_http_get") as get:
            with self.assertRaises(grok_session.RenewError):
                grok_session._token_endpoint("http://example.test")
            get.assert_not_called()

    def test_signature_binds_filename_and_digest(self):
        key = Ed25519PrivateKey.generate()
        sig = key.sign(updater.signed_message("one", "digest"))
        with patch.object(updater, "RELEASE_KEY", key.public_key().public_bytes_raw()):
            updater.verify_signature("one","digest",sig)
            for args in [("two","digest",sig), ("one","other",sig), ("one","digest",b"")]:
                with self.assertRaises(RuntimeError):
                    updater.verify_signature(*args)
