"""Gemini 额度：读本机 Antigravity 的 language_server（Google 已把 Gemini 订阅迁到 Antigravity）。

Antigravity 启动后会在 ~/.gemini/antigravity/daemon/hub_<port>.json 写端口和 csrf token，
配额走 exa.language_server_pb.LanguageServerService/RetrieveUserQuotaSummary。
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import os
import pathlib
import subprocess
import time

import requests
import urllib3

urllib3.disable_warnings()

from .base import ProviderResult, metric, need_config, win

ID = "gemini"
NAME = "Gemini"
DAEMON = pathlib.Path.home() / ".gemini/antigravity/daemon"
APP = pathlib.Path(os.environ.get("LOCALAPPDATA", "")) / "Programs/antigravity/Antigravity.exe"
SVC = "exa.language_server_pb.LanguageServerService"


def _alive(pid: int) -> bool:
    try:
        import ctypes
        h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))
        if h:
            ctypes.windll.kernel32.CloseHandle(h)
            return True
    except Exception:
        pass
    return False


def hub() -> dict | None:
    """最新一个还活着的 Antigravity 本地服务。"""
    try:
        files = sorted(DAEMON.glob("hub_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    except Exception:
        return None
    for f in files[:8]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        if d.get("httpsPort") and d.get("csrfToken") and _alive(d.get("pid", 0)):
            return d
    return None


def _post(d: dict, method: str, body: dict | None = None) -> dict:
    h = {"X-Codeium-Csrf-Token": d["csrfToken"], "Connect-Protocol-Version": "1",
         "Content-Type": "application/json"}
    r = requests.post(f"https://127.0.0.1:{d['httpsPort']}/{SVC}/{method}",
                      json=body or {}, headers=h, timeout=12, verify=False)
    if r.status_code != 200:
        raise RuntimeError(f"HTTP {r.status_code}: {r.text[:160]}")
    return r.json()


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def launch_app() -> bool:
    if hub():
        return True
    if not APP.exists():
        return False
    try:
        subprocess.Popen([str(APP)], close_fds=True,
                         creationflags=getattr(subprocess, "DETACHED_PROCESS", 0))
        return True
    except Exception:
        return False


def fetch(cfg: dict) -> ProviderResult:
    d = hub()
    if not d:
        r = need_config(ID, NAME, "Antigravity 没在运行；打开后会自动读取 Gemini 额度")
        if not APP.exists():
            r.note = "本机没找到 Antigravity，安装后才有 Gemini 额度可读"
        return r

    r = ProviderResult(id=ID, name=NAME, configured=True)
    try:
        q = _post(d, "RetrieveUserQuotaSummary").get("response") or {}
        groups = q.get("groups") or []
        if not groups:
            r.error = "Antigravity 没返回配额分组"
            r.fetched_at = time.time()
            return r

        gem = next((g for g in groups if "Gemini" in (g.get("displayName") or "")), groups[0])
        other = next((g for g in groups if g is not gem), None)

        buckets = gem.get("buckets") or []
        weekly = next((b for b in buckets if b.get("window") == "weekly"), None)
        five = next((b for b in buckets if b.get("window") == "5h"), None)
        for b in (five, weekly):
            if not b:
                continue
            frac = b.get("remainingFraction")
            if frac is None:
                continue
            label = "5 小时" if b.get("window") == "5h" else "本周"
            r.windows.append(win(label, (1 - float(frac)) * 100,
                                 _epoch(b.get("resetTime")),
                                 f"剩余 {float(frac) * 100:.0f}%"))

        if other:
            ob = {b.get("window"): b for b in (other.get("buckets") or [])}
            parts = []
            for key, name in (("5h", "5h"), ("weekly", "本周")):
                b = ob.get(key)
                if b and b.get("remainingFraction") is not None:
                    parts.append(f"{name} {float(b['remainingFraction']) * 100:.0f}%")
            if parts:
                r.metrics.append(metric("Claude / GPT 模型", " · ".join(parts)))

        try:
            st = _post(d, "GetUserStatus").get("userStatus") or {}
            info = (st.get("planStatus") or {}).get("planInfo") or {}
            r.plan = info.get("planName") or ""
            r.account = st.get("email") or ""
        except Exception:
            pass
        if not r.plan:
            r.plan = "Antigravity"
        r.ok = bool(r.windows)
        if not r.ok:
            r.error = "Antigravity 返回里没有额度桶"
    except Exception as e:
        r.error = f"{type(e).__name__}: {str(e)[:160]}"
    r.fetched_at = time.time()
    return r