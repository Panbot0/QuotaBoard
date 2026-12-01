"""Codex（ChatGPT 订阅）用量：读本机 ~/.codex/auth.json，调用 Codex CLI 同源接口。"""
from __future__ import annotations

import json
import os
import pathlib
import time

import requests

from .base import ProviderResult, metric, need_config, win

ID = "codex"
NAME = "Codex"
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
TOKEN_URL = "https://auth.openai.com/oauth/token"
# Codex CLI 的公开 client id（安装型应用，不敏感）
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"

_cache: dict = {"token": None, "at": 0.0}


def auth_path() -> pathlib.Path:
    home = os.environ.get("CODEX_HOME")
    base = pathlib.Path(home) if home else pathlib.Path.home() / ".codex"
    return base / "auth.json"


def _refresh(refresh_token: str) -> str | None:
    if _cache["token"] and time.time() - _cache["at"] < 3000:
        return _cache["token"]
    try:
        r = requests.post(TOKEN_URL, data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": refresh_token,
            "scope": "openid profile email",
        }, timeout=25)
        if r.status_code != 200:
            return None
        tok = r.json().get("access_token")
        if tok:
            _cache.update(token=tok, at=time.time())
        return tok
    except Exception:
        return None


def _label(seconds: int | None) -> str:
    if not seconds:
        return "窗口"
    days = seconds / 86400
    if days >= 6:
        return "7 天窗口"
    hours = seconds / 3600
    if hours >= 1:
        return f"{hours:g} 小时窗口"
    return f"{seconds // 60} 分钟窗口"


def fetch(cfg: dict) -> ProviderResult:
    p = auth_path()
    if not p.exists():
        return need_config(ID, NAME, "未找到 ~/.codex/auth.json，请先运行 codex 登录")
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:
        r = ProviderResult(id=ID, name=NAME, error=f"读取 auth.json 失败: {e}")
        r.fetched_at = time.time()
        return r
    tokens = d.get("tokens") or {}
    access = tokens.get("access_token")
    if not access:
        return need_config(ID, NAME, "auth.json 里没有 access_token（当前是 API Key 模式）")

    r = ProviderResult(id=ID, name=NAME, configured=True)
    headers = {"Authorization": f"Bearer {access}", "User-Agent": "codex-cli/0.0.0",
               "Accept": "application/json"}
    acc = tokens.get("account_id")
    if acc:
        headers["chatgpt-account-id"] = acc

    try:
        resp = requests.get(USAGE_URL, headers=headers, timeout=25)
        if resp.status_code == 401:
            new = _refresh(tokens.get("refresh_token", ""))
            if not new:
                r.error = "令牌已过期，请在终端跑一次 codex 重新登录"
                r.fetched_at = time.time()
                return r
            headers["Authorization"] = f"Bearer {new}"
            resp = requests.get(USAGE_URL, headers=headers, timeout=25)
        if resp.status_code != 200:
            r.error = f"HTTP {resp.status_code}: {resp.text[:160]}"
            r.fetched_at = time.time()
            return r

        data = resp.json()
        r.plan = (data.get("plan_type") or "unknown").capitalize()
        r.account = data.get("email") or ""
        limit = data.get("rate_limit") or {}
        for key, w in (("primary_window", limit.get("primary_window")),
                       ("secondary_window", limit.get("secondary_window"))):
            if not w:
                continue
            r.windows.append(win(_label(w.get("limit_window_seconds")),
                                 w.get("used_percent"),
                                 w.get("reset_at"),
                                 f"{int(w.get('limit_window_seconds', 0) // 3600)} 小时一个周期"
                                 if w.get("limit_window_seconds") else ""))
        credits = data.get("credits") or {}
        if credits:
            r.metrics.append(metric("额外额度（credits）", credits.get("balance", "0")))
        rev = data.get("rate_limit_reset_credits") or {}
        if rev:
            r.metrics.append(metric("额度重置券", f"{rev.get('available_count', 0)} 张"))
        if limit.get("limit_reached"):
            r.note = "当前窗口已用满，等重置或换模型"
        r.ok = True
    except Exception as e:
        r.error = f"{type(e).__name__}: {e}"
    r.fetched_at = time.time()
    return r