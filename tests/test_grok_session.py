"""Grok 会话续期：对齐官方 CLI 的刷新、轮换和 auth.json.lock。

夹具里的令牌都是占位符，不是真实凭据。
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.providers import grok
from app.providers import grok_session


def _rfc(delta_s: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + delta_s))


def _entry(**over) -> dict:
    base = {
        "key": "access-old",
        "auth_mode": "oidc",
        "create_time": _rfc(-7200),
        "expires_at": _rfc(-60),
        "refresh_token": "refresh-old",
        "oidc_issuer": "",
        "oidc_client_id": "client-from-file",
        "user_id": "user-1",
        "email": "person@example.com",
        "principal_type": "Team",
        "principal_id": "team-1",
        "team_name": "Keep Me",
    }
    base.update(over)
    return base


class _IdP(BaseHTTPRequestHandler):
    posts: list[dict]
    mode: str
    token_path: str

    def log_message(self, fmt, *args):
        return

    def do_GET(self):
        if self.path.rstrip("/").endswith("/.well-known/openid-configuration"):
            body = json.dumps({
                "issuer": f"http://127.0.0.1:{self.server.server_address[1]}",
                "authorization_endpoint": f"http://127.0.0.1:{self.server.server_address[1]}/authorize",
                "token_endpoint": f"http://127.0.0.1:{self.server.server_address[1]}{self.token_path}",
            }).encode()
            self._send(200, body)
            return
        self._send(404, b"{}")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length).decode()
        form = {k: v[0] for k, v in parse_qs(raw).items()}
        self.posts.append({"path": self.path, "form": form})
        if self.mode == "invalid_grant":
            self._send(400, b'{"error":"invalid_grant"}')
            return
        if self.mode == "invalid_client":
            self._send(401, b'{"error":"invalid_client"}')
            return
        if self.mode == "once":
            body = {
                "access_token": "access-new",
                "expires_in": 3600,
            }
        else:
            body = {
                "access_token": "access-new",
                "refresh_token": "refresh-new",
                "expires_in": 3600,
            }
        self._send(200, json.dumps(body).encode())

    def _send(self, code: int, body: bytes):
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class GrokSessionTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self._old = os.environ.get("GROK_HOME")
        os.environ["GROK_HOME"] = str(self.home)
        grok_session._discovery_cache.clear()
        self.posts: list[dict] = []
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _IdP)
        self.httpd.posts = self.posts
        self.httpd.mode = "rotate"
        self.httpd.token_path = "/oauth/token"
        _IdP.posts = self.posts
        _IdP.mode = "rotate"
        _IdP.token_path = "/oauth/token"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.issuer = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.thread.join(timeout=3)
        self.httpd.server_close()
        if self._old is None:
            os.environ.pop("GROK_HOME", None)
        else:
            os.environ["GROK_HOME"] = self._old
        self.tmp.cleanup()

    def write_auth(self, scopes: dict) -> None:
        path = self.home / "auth.json"
        path.write_text(json.dumps(scopes), encoding="utf-8")

    def read_auth(self) -> dict:
        return json.loads((self.home / "auth.json").read_text(encoding="utf-8"))

    def oidc(self, **over) -> dict:
        return {
            f"{self.issuer}::client-from-file": _entry(oidc_issuer=self.issuer, **over),
            "xai::api_key": {"key": "api-key-should-not-win", "auth_mode": "api_key"},
            "other::kept": {"key": "leave-this", "note": "untouched"},
        }

    def test_expired_oidc_refreshes_rotates_and_keeps_other_scopes(self):
        self.write_auth(self.oidc())
        token = grok_session.ensure_access_token()
        self.assertEqual(token, "access-new")
        self.assertEqual(len(self.posts), 1)
        form = self.posts[0]["form"]
        self.assertEqual(form["grant_type"], "refresh_token")
        self.assertEqual(form["refresh_token"], "refresh-old")
        self.assertEqual(form["client_id"], "client-from-file")
        self.assertEqual(form["principal_type"], "Team")
        self.assertEqual(form["principal_id"], "team-1")
        saved = self.read_auth()
        scope = f"{self.issuer}::client-from-file"
        self.assertEqual(saved[scope]["key"], "access-new")
        self.assertEqual(saved[scope]["refresh_token"], "refresh-new")
        self.assertEqual(saved[scope]["team_name"], "Keep Me")
        self.assertEqual(saved[scope]["email"], "person@example.com")
        self.assertEqual(saved["other::kept"]["key"], "leave-this")
        self.assertEqual(saved["xai::api_key"]["key"], "api-key-should-not-win")
        self.assertNotIn("auth.x.ai", self.posts[0]["path"])

    def test_omitted_refresh_token_keeps_the_previous_one(self):
        _IdP.mode = "once"
        self.httpd.mode = "once"
        self.write_auth(self.oidc())
        grok_session.ensure_access_token()
        saved = self.read_auth()
        scope = f"{self.issuer}::client-from-file"
        self.assertEqual(saved[scope]["key"], "access-new")
        self.assertEqual(saved[scope]["refresh_token"], "refresh-old")

    def test_fresh_token_does_not_call_the_issuer(self):
        self.write_auth(self.oidc(expires_at=_rfc(3600)))
        token = grok_session.ensure_access_token()
        self.assertEqual(token, "access-old")
        self.assertEqual(self.posts, [])

    def test_invalid_grant_does_not_rewrite_and_asks_for_relogin(self):
        _IdP.mode = "invalid_grant"
        self.httpd.mode = "invalid_grant"
        original = self.oidc()
        self.write_auth(original)
        before = (self.home / "auth.json").read_text(encoding="utf-8")
        with self.assertRaises(grok_session.RenewError) as caught:
            grok_session.ensure_access_token()
        self.assertTrue(caught.exception.relogin)
        self.assertEqual((self.home / "auth.json").read_text(encoding="utf-8"), before)
        self.assertNotIn("refresh-old", str(caught.exception))
        self.assertNotIn("access-old", str(caught.exception))

    def _hold_lock(self, lock_path: Path, seconds: float, auth_path: Path | None = None,
                   payload: str | None = None) -> subprocess.Popen:
        """子进程用和正式代码相同的锁（Unix flock / Windows LockFileEx）。"""
        script = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
from app.providers.grok_session import _lock_exclusive, _unlock
lock_path, seconds = sys.argv[2], float(sys.argv[3])
fh = open(lock_path, "a+b")
deadline = time.time() + 5
while True:
    try:
        _lock_exclusive(fh)
        break
    except BlockingIOError:
        if time.time() > deadline:
            raise SystemExit(2)
        time.sleep(0.02)
if len(sys.argv) > 5:
    open(sys.argv[4], "w", encoding="utf-8").write(sys.argv[5])
time.sleep(seconds)
_unlock(fh)
fh.close()
"""
        args = [sys.executable, "-c", script, str(Path(__file__).resolve().parents[1]),
                str(lock_path), str(seconds)]
        if auth_path is not None:
            args.extend([str(auth_path), payload or ""])
        return subprocess.Popen(args)

    def _lock_held(self, lock_path: Path) -> bool:
        if not lock_path.exists():
            return False
        fh = open(lock_path, "a+b")
        try:
            grok_session._lock_exclusive(fh)
        except BlockingIOError:
            fh.close()
            return True
        grok_session._unlock(fh)
        fh.close()
        return False

    def test_sibling_lock_adopts_rotated_session_without_a_second_refresh(self):
        self.write_auth(self.oidc())
        lock_path = self.home / "auth.json.lock"
        auth_path = self.home / "auth.json"
        scope = f"{self.issuer}::client-from-file"
        sibling = self.oidc(key="access-sibling", refresh_token="refresh-sibling",
                            expires_at=_rfc(7200))
        proc = self._hold_lock(lock_path, 0.8, auth_path, json.dumps(sibling))
        deadline = time.time() + 5
        while time.time() < deadline and not self._lock_held(lock_path):
            time.sleep(0.02)
        self.assertTrue(self._lock_held(lock_path), "sibling never took the lock")
        token = grok_session.ensure_access_token(lock_timeout=5)
        proc.wait(timeout=5)
        self.assertEqual(token, "access-sibling")
        self.assertEqual(self.posts, [])
        self.assertEqual(self.read_auth()[scope]["refresh_token"], "refresh-sibling")

    def test_lock_timeout_does_not_spend_the_refresh_token(self):
        self.write_auth(self.oidc())
        lock_path = self.home / "auth.json.lock"
        proc = self._hold_lock(lock_path, 3)
        deadline = time.time() + 5
        while time.time() < deadline and not self._lock_held(lock_path):
            time.sleep(0.02)
        self.assertTrue(self._lock_held(lock_path), "sibling never took the lock")
        with self.assertRaises(grok_session.RenewError) as caught:
            grok_session.ensure_access_token(lock_timeout=0.4)
        proc.wait(timeout=5)
        self.assertTrue(caught.exception.relogin)
        self.assertEqual(self.posts, [])
        self.assertEqual(self.read_auth()[f"{self.issuer}::client-from-file"]["refresh_token"],
                         "refresh-old")

    def test_billing_401_refreshes_once_then_reads_quota(self):
        self.write_auth(self.oidc(expires_at=_rfc(3600)))
        calls = {"n": 0}

        class Resp:
            def __init__(self, code, payload):
                self.status_code = code
                self._payload = payload
                self.text = json.dumps(payload)

            def json(self):
                return self._payload

        def fake_get(url, headers=None, timeout=0):
            if "billing" not in str(url):
                return Resp(404, {})
            calls["n"] += 1
            if calls["n"] == 1:
                self.assertEqual(headers["Authorization"], "Bearer access-old")
                return Resp(401, {})
            self.assertEqual(headers["Authorization"], "Bearer access-new")
            return Resp(200, {"config": {
                "currentPeriod": {"type": "USAGE_PERIOD_TYPE_WEEKLY", "end": _rfc(86400)},
                "creditUsagePercent": 12,
            }})

        original = grok.requests.get
        grok.requests.get = fake_get
        try:
            result = grok.fetch({})
        finally:
            grok.requests.get = original
        self.assertTrue(result.ok, result.error)
        self.assertEqual(calls["n"], 2)
        self.assertEqual(len(self.posts), 1)
        self.assertEqual(result.action, "")

    def test_rejected_refresh_surfaces_relogin_without_the_token(self):
        _IdP.mode = "invalid_grant"
        self.httpd.mode = "invalid_grant"
        self.write_auth(self.oidc(expires_at=_rfc(3600)))

        class Resp:
            status_code = 401
            text = ""

            def json(self):
                return {}

        original = grok.requests.get
        grok.requests.get = lambda *a, **k: Resp()
        try:
            result = grok.fetch({})
        finally:
            grok.requests.get = original
        self.assertFalse(result.ok)
        self.assertEqual(result.action, "grok-login")
        self.assertIn("重新登录", result.error)
        self.assertNotIn("refresh-old", result.error)
        self.assertNotIn("access-old", result.error)

    def test_missing_cli_message_is_chinese_and_does_not_spawn(self):
        spawned = []
        original = grok.subprocess.Popen
        grok.subprocess.Popen = lambda *a, **k: spawned.append((a, k))
        try:
            info = grok.login(environ={}, home=self.home, which=lambda name: None)
        finally:
            grok.subprocess.Popen = original
        self.assertFalse(info["started"])
        self.assertIn("没找到 grok", info["message"])
        self.assertEqual(spawned, [])

    def test_login_finds_home_bin_and_uses_a_visible_console(self):
        bin_dir = self.home / ".grok" / "bin"
        bin_dir.mkdir(parents=True)
        exe = bin_dir / "grok.exe"
        exe.write_text("", encoding="utf-8")
        spawned = []

        def fake_popen(args, **kwargs):
            spawned.append((args, kwargs))

            class Proc:
                pass

            return Proc()

        original = grok.subprocess.Popen
        grok.subprocess.Popen = fake_popen
        try:
            info = grok.login(environ={}, home=self.home, which=lambda name: None)
        finally:
            grok.subprocess.Popen = original
        self.assertTrue(info["started"], info["message"])
        args, kwargs = spawned[0]
        joined = " ".join(args)
        self.assertIn("login", joined)
        self.assertIn(str(exe), joined)
        flags = kwargs.get("creationflags", 0)
        self.assertFalse(flags & grok.CREATE_NO_WINDOW)
        self.assertIn("重新登录", info["message"])

    def test_windows_login_keeps_a_console_open(self):
        argv = grok.windows_login_argv(r"C:\Users\A B\.grok\bin\grok.exe")
        self.assertEqual(argv[0], "cmd.exe")
        self.assertEqual(argv[1], "/k")
        self.assertIn("login", argv[2])
        self.assertIn(r"C:\Users\A B\.grok\bin\grok.exe", argv[2])
        self.assertEqual(grok.CREATE_NEW_CONSOLE & grok.CREATE_NO_WINDOW, 0)

    def test_status_is_read_only(self):
        self.write_auth(self.oidc(expires_at=_rfc(-60)))
        st = grok.status()
        self.assertTrue(st["has_session"])
        self.assertFalse(st["fresh"])
        self.assertEqual(self.posts, [])
        self.assertNotIn("refresh-old", json.dumps(st))
        self.assertNotIn("access-old", json.dumps(st))


if __name__ == "__main__":
    unittest.main()
