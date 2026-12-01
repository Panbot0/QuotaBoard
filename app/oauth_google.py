"""Google 账号 OAuth（Gemini CLI 同款 installed-app 客户端，本机回环回调）。"""
from __future__ import annotations

import http.server
import json
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser

import requests

from . import config

# 当前 Gemini 额度走本机反重力，不使用这条旧登录。
# 客户端不写进仓库；只有自行准备 OAuth 客户端时才读环境变量。
CLIENT_ID = os.environ.get("GEMINI_OAUTH_CLIENT_ID", "")
CLIENT_SECRET = os.environ.get("GEMINI_OAUTH_CLIENT_SECRET", "")
SCOPES = ("https://www.googleapis.com/auth/cloud-platform "
          "https://www.googleapis.com/auth/userinfo.email "
          "https://www.googleapis.com/auth/userinfo.profile openid")
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
TOKEN_PATH = config.DATA / "gemini_token.json"

_state = {"status": "idle", "message": "", "at": 0.0}
_lock = threading.Lock()


def load_token() -> dict:
    try:
        return json.loads(TOKEN_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_token(t: dict) -> None:
    TOKEN_PATH.write_text(json.dumps(t, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(TOKEN_PATH, 0o600)
    except Exception:
        pass


def status() -> dict:
    with _lock:
        return dict(_state)


def access_token() -> str | None:
    t = load_token()
    at = t.get("access_token")
    if at and t.get("expiry", 0) > time.time() + 60:
        return at
    rt = t.get("refresh_token")
    if not rt:
        return at or None
    try:
        r = requests.post(TOKEN_URL, data={
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "grant_type": "refresh_token", "refresh_token": rt,
        }, timeout=25)
        if r.status_code != 200:
            return at or None
        d = r.json()
        t.update(access_token=d["access_token"],
                 expiry=time.time() + d.get("expires_in", 3600) - 60)
        save_token(t)
        return t["access_token"]
    except Exception:
        return at or None


def _set(status_value: str, message: str = "") -> None:
    with _lock:
        _state.update(status=status_value, message=message, at=time.time())


def start_login() -> dict:
    if not CLIENT_ID or not CLIENT_SECRET:
        _set("error", "Gemini 额度请让反重力（Antigravity）保持运行。旧的 Google 登录未配置。")
        return status()
    if status()["status"] == "running":
        return status()
    _set("running", "等待浏览器授权…")
    threading.Thread(target=_flow, daemon=True).start()
    return status()


def _flow() -> None:
    code_holder: dict = {}
    done = threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.urlparse(self.path)
            if q.path != "/oauth2callback":
                self.send_response(404)
                self.end_headers()
                return
            params = urllib.parse.parse_qs(q.query)
            if "code" in params:
                code_holder["code"] = params["code"][0]
                body = "<h3>授权成功，可以关闭这个页面回到额度看板。</h3>"
            else:
                code_holder["error"] = params.get("error", ["unknown"])[0]
                body = f"<h3>授权失败：{code_holder['error']}</h3>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body.encode("utf-8"))
            done.set()

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    port = srv.server_address[1]
    redirect = f"http://127.0.0.1:{port}/oauth2callback"
    threading.Thread(target=srv.handle_request, daemon=True).start()

    params = {
        "client_id": CLIENT_ID,
        "redirect_uri": redirect,
        "response_type": "code",
        "scope": SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "state": secrets.token_urlsafe(16),
    }
    webbrowser.open(f"{AUTH_URL}?{urllib.parse.urlencode(params)}")
    if not done.wait(timeout=300):
        srv.server_close()
        _set("error", "授权超时（5 分钟），重新点一次登录")
        return
    srv.server_close()

    if code_holder.get("error") or "code" not in code_holder:
        _set("error", f"授权被拒绝：{code_holder.get('error')}")
        return
    try:
        r = requests.post(TOKEN_URL, data={
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code",
            "code": code_holder["code"],
            "redirect_uri": redirect,
        }, timeout=30)
        d = r.json()
        if "access_token" not in d:
            _set("error", f"换令牌失败：{d.get('error_description') or d}")
            return
        save_token({
            "access_token": d["access_token"],
            "refresh_token": d.get("refresh_token", ""),
            "expiry": time.time() + d.get("expires_in", 3600) - 60,
            "saved_at": time.time(),
        })
        _set("ok", "授权成功")
    except Exception as e:
        _set("error", f"{type(e).__name__}: {e}")