"""Grok（SuperGrok 订阅）：读本机 ~/.grok/auth.json，用 Grok CLI 同源计费接口。

访问令牌过期或计费接口返回 401/403 时，按官方 CLI 的方式续期并重试。
续不上时，卡片上的「重新登录」会打开可见终端运行 `grok login`。
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import requests

from . import grok_session
from .base import ProviderResult, bal, metric, need_config, win
from .grok_session import RenewError, auth_path

ID = "grok"
NAME = "Grok"
BILLING = "https://cli-chat-proxy.grok.com/v1/billing?format=credits"
SUBS = "https://grok.com/rest/subscriptions"
CREATE_NEW_CONSOLE = 0x00000010
CREATE_NO_WINDOW = 0x08000000

TIERS = {
    "SUBSCRIPTION_TIER_GROK_PRO": "SuperGrok",
    "SUBSCRIPTION_TIER_GROK_PRO_HEAVY": "SuperGrok Heavy",
    "SUBSCRIPTION_TIER_X_PREMIUM": "X Premium",
    "SUBSCRIPTION_TIER_X_PREMIUM_PLUS": "X Premium+",
}

MISSING_CLI = (
    "没找到 grok 命令。登录文件可能还在，但 grok.exe 不在 PATH，"
    "也不在用户目录的 .grok\\bin。请先安装 Grok CLI"
    "（PowerShell：irm https://x.ai/cli/install.ps1 | iex），"
    "装好后重新打开看板，再点「重新登录」。"
)


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def candidate_paths(home: Path, environ: dict) -> list[Path]:
    dirs: list[Path] = []
    grok_home = environ.get("GROK_HOME")
    if grok_home:
        dirs.append(Path(grok_home) / "bin")
    dirs.append(home / ".grok" / "bin")
    dirs.append(home / ".local" / "bin")
    appdata = environ.get("APPDATA")
    if appdata:
        dirs.append(Path(appdata) / "npm")
    local = environ.get("LOCALAPPDATA")
    if local:
        dirs.append(Path(local) / "grok" / "bin")
    names = ("grok.exe", "grok.cmd", "grok")
    seen: set[str] = set()
    out: list[Path] = []
    for directory in dirs:
        for name in names:
            path = directory / name
            key = str(path)
            if key in seen:
                continue
            seen.add(key)
            out.append(path)
    return out


def resolve_grok(environ: dict | None = None, home: Path | None = None, which=None) -> str | None:
    environ = os.environ if environ is None else environ
    home = Path.home() if home is None else Path(home)
    finder = shutil.which if which is None else which
    override = environ.get("GROK_CLI_BIN")
    if override and os.path.isfile(override):
        return override
    for name in ("grok", "grok.exe", "grok.cmd"):
        found = finder(name)
        if found and os.path.isfile(found):
            return found
    for path in candidate_paths(home, environ):
        if path.is_file():
            return str(path)
    return None


def windows_login_argv(exe: str) -> list[str]:
    """可见的 cmd 窗口里执行 grok login，窗口留着，方便看到失败原因。"""
    return ["cmd.exe", "/k", subprocess.list2cmdline([exe, "login"])]


def _spawn_login(exe: str) -> None:
    if sys.platform == "win32":
        # CREATE_NEW_CONSOLE 让无控制台的看板也能弹出终端。不用 CREATE_NO_WINDOW。
        subprocess.Popen(
            windows_login_argv(exe),
            creationflags=CREATE_NEW_CONSOLE,
            close_fds=True,
        )
        return
    subprocess.Popen([exe, "login"], start_new_session=True, close_fds=True)


def login(environ: dict | None = None, home: Path | None = None, which=None) -> dict:
    exe = resolve_grok(environ, home, which)
    if not exe:
        return {"started": False, "message": MISSING_CLI}
    try:
        _spawn_login(exe)
    except Exception as exc:
        return {"started": False, "message": f"没能启动 grok 登录：{type(exc).__name__}"}
    return {
        "started": True,
        "message": "已打开终端窗口，请在浏览器里完成重新登录。完成后额度会自动重取。",
    }


def status() -> dict:
    """给界面轮询。只看过期时间，不续期，也不把令牌放进返回值。"""
    installed = resolve_grok() is not None
    path = auth_path()
    revision = ""
    has_session = False
    fresh = False
    if path.is_file():
        st = path.stat()
        revision = f"{getattr(st, 'st_mtime_ns', int(st.st_mtime * 1e9))}:{st.st_size}"
        try:
            _store, _scope, entry = grok_session.read_choice()
        except RenewError:
            entry = None
        if entry and isinstance(entry.get("key"), str) and entry["key"]:
            has_session = True
            fresh = not grok_session.access_stale(entry, time.time(), grok_session.early_secs())
    if not installed:
        message = "没找到 grok 命令"
    elif not has_session:
        message = "还没有 Grok 登录"
    elif not fresh:
        message = "登录已过期"
    else:
        message = "已登录"
    return {
        "installed": installed,
        "has_session": has_session,
        "fresh": fresh,
        "revision": revision,
        "message": message,
    }


def _from_renew(err: RenewError) -> ProviderResult:
    if err.missing:
        result = need_config(ID, NAME, str(err))
    else:
        result = ProviderResult(id=ID, name=NAME, configured=True, error=str(err))
        result.fetched_at = time.time()
    if err.relogin:
        result.action = "grok-login"
    return result


def _headers(token: str) -> dict:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json",
        "User-Agent": "grok-cli",
    }


def _fill(result: ProviderResult, resp: requests.Response, headers: dict) -> ProviderResult | None:
    """200 时填好结果。其它状态返回 None，由调用方决定要不要续期。"""
    if resp.status_code != 200:
        return None
    data = (resp.json() or {}).get("config") or {}
    period = data.get("currentPeriod") or {}
    ptype = period.get("type", "")
    plabel = {"USAGE_PERIOD_TYPE_WEEKLY": "本周", "USAGE_PERIOD_TYPE_MONTHLY": "本月"}.get(ptype, "本周期")
    end = _epoch(period.get("end") or data.get("billingPeriodEnd"))
    result.windows.append(win(
        plabel, data.get("creditUsagePercent"), end,
        "订阅额度按周期重置" if end else "",
    ))
    for prod in data.get("productUsage") or []:
        result.metrics.append(metric(prod.get("product", "?"), f"{prod.get('usagePercent', 0):g}%"))
    prepaid = data.get("prepaidBalance")
    if isinstance(prepaid, dict) and float(prepaid.get("val") or 0) > 0:
        result.balances.append(bal("预付费余额", prepaid.get("val"), "USD"))
    try:
        sub = requests.get(SUBS, headers=headers, timeout=15)
        if sub.status_code == 200:
            body = sub.json() or {}
            dom = body.get("dominantPlan") or {}
            plan = dom.get("plan")
            subs = body.get("subscriptions") or []
            tier = subs[0].get("tier") if subs else None
            result.plan = TIERS.get(tier or "", (plan or "").replace("super", "Super"))
            if not result.plan and tier:
                result.plan = tier.replace("SUBSCRIPTION_TIER_", "").replace("_", " ").title()
    except Exception:
        pass
    if not result.plan:
        result.plan = "订阅"
    result.ok = True
    return result


def fetch(cfg: dict) -> ProviderResult:
    try:
        token = grok_session.ensure_access_token()
    except RenewError as err:
        return _from_renew(err)

    result = ProviderResult(id=ID, name=NAME, configured=True)
    headers = _headers(token)
    try:
        resp = requests.get(BILLING, headers=headers, timeout=25)
        if resp.status_code in (401, 403):
            try:
                token = grok_session.ensure_access_token(rejected_key=token)
            except RenewError as err:
                return _from_renew(err)
            headers = _headers(token)
            resp = requests.get(BILLING, headers=headers, timeout=25)
            if resp.status_code in (401, 403):
                result.error = "登录已失效，自动续期后仍然无法读取额度。请点「重新登录」。"
                result.action = "grok-login"
                result.fetched_at = time.time()
                return result
        filled = _fill(result, resp, headers)
        if filled is None:
            result.error = f"HTTP {resp.status_code}: {resp.text[:160]}"
    except RenewError as err:
        return _from_renew(err)
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    result.fetched_at = time.time()
    return result
