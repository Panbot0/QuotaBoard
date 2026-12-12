"""Codex（ChatGPT 订阅）用量：读本机 ~/.codex/auth.json，调用 Codex CLI 同源接口。"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import time

import requests

from ..secretbox import read_session, seal_session
from ..accounts import profile_env, spawn_login
from .base import ProviderResult, metric, need_config, token_claims, win

ID = "codex"
NAME = "Codex"
USAGE_URL = "https://chatgpt.com/backend-api/wham/usage"
TOKEN_URL = "https://auth.openai.com/oauth/token"
# Codex CLI 的公开 client id（安装型应用，不敏感）
CLIENT_ID = "app_EMoamEEZ73f0CkXaXp7hrann"

_cache: dict[pathlib.Path, tuple[str, str, float]] = {}


def auth_path() -> pathlib.Path:
    home = os.environ.get("CODEX_HOME")
    base = pathlib.Path(home) if home else pathlib.Path.home() / ".codex"
    return base / "auth.json"


def start_login(profile: pathlib.Path | None):
    exe = shutil.which("codex.exe") or shutil.which("codex")
    if not exe or pathlib.Path(exe).suffix.lower() in (".cmd", ".bat"):
        # npm 的 Windows 安装通常通过 .cmd 暴露 codex。
        exe = shutil.which("codex.cmd")
    if not exe:
        raise RuntimeError("请先安装 Codex CLI，并将 codex 加入 PATH")
    args = [exe, "-c", "cli_auth_credentials_store=file", "login"]
    return spawn_login(args, profile, profile_env(profile) if profile is not None else None)


def _refresh(path: pathlib.Path, refresh_token: str) -> str | None:
    if not refresh_token:
        return None
    cached = _cache.get(path)
    if cached and cached[0] == refresh_token and time.time() - cached[2] < 3000:
        return cached[1]
    try:
        r = requests.post(TOKEN_URL, data={
            "grant_type": "refresh_token",
            "client_id": CLIENT_ID,
            "refresh_token": refresh_token,
            "scope": "openid profile email",
        }, timeout=25, allow_redirects=False)
        if r.status_code != 200:
            return None
        tok = r.json().get("access_token")
        if tok:
            _cache[path] = (refresh_token, tok, time.time())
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
    profile = cfg.get("profile")
    p = profile / ".codex/auth.json" if profile is not None else auth_path()
    if not p.exists():
        return need_config(ID, NAME, "还没有 Codex 会话，请打开「编辑配置」登录")
    try:
        if profile is not None:
            seal_session(p)
        d = read_session(p)
    except Exception as e:
        r = ProviderResult(id=ID, name=NAME, error="无法读取登录凭据，请检查当前用户权限")
        r.fetched_at = time.time()
        return r
    tokens = d.get("tokens") or {}
    access = tokens.get("access_token")
    if not access:
        return need_config(ID, NAME, "auth.json 里没有 access_token（当前是 API Key 模式）")

    identity = token_claims(tokens.get("id_token", ""))
    profile_claim = token_claims(access).get("https://api.openai.com/profile")
    profile_email = profile_claim.get("email") if isinstance(profile_claim, dict) else ""
    r = ProviderResult(id=ID, name=NAME, configured=True,
                       account=identity.get("email") or profile_email or identity.get("name") or "")
    headers = {"Authorization": f"Bearer {access}", "User-Agent": "codex-cli/0.0.0",
               "Accept": "application/json"}
    acc = tokens.get("account_id")
    if acc:
        headers["chatgpt-account-id"] = acc

    try:
        resp = requests.get(USAGE_URL, headers=headers, timeout=25)
        if resp.status_code == 401:
            new = _refresh(p, tokens.get("refresh_token", ""))
            if not new:
                r.error = "令牌已过期，请在「编辑配置」中重新登录"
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
        r.account = data.get("email") or r.account
        limit = data.get("rate_limit") or {}
        for key in ("primary_window", "secondary_window"):
            w = limit.get(key)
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
