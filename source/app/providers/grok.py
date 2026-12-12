"""Grok（SuperGrok 订阅）：读本机 ~/.grok/auth.json，用 Grok CLI 同源计费接口。

访问令牌过期或计费接口返回 401/403 时，按官方 CLI 的方式续期并重试。
续不上时，卡片上的「重新登录」会打开可见终端运行 `grok login`。
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import shutil
import threading
import time
import webbrowser
from pathlib import Path

import requests

from . import grok_session
from ..secretbox import read_session, seal_session
from .base import ProviderResult, bal, metric, need_config, win
from ..accounts import profile_env, spawn_login
from .grok_session import RenewError, auth_path

ID = "grok"
NAME = "Grok"
BILLING = "https://cli-chat-proxy.grok.com/v1/billing?format=credits"
SUBS = "https://grok.com/rest/subscriptions"
XAI_ISSUER = "https://auth.x.ai"
XAI_CLIENT_ID = "b1a00492-073a-47ea-816f-4c329264a828"
XAI_DEVICE_ENDPOINT = f"{XAI_ISSUER}/oauth2/device/code"
XAI_TOKEN_ENDPOINT = f"{XAI_ISSUER}/oauth2/token"
XAI_SCOPE = f"{XAI_ISSUER}::{XAI_CLIENT_ID}"

TIERS = {
    "SUBSCRIPTION_TIER_GROK_PRO": "SuperGrok",
    "SUBSCRIPTION_TIER_GROK_PRO_HEAVY": "SuperGrok Heavy",
    "SUBSCRIPTION_TIER_X_PREMIUM": "X Premium",
    "SUBSCRIPTION_TIER_X_PREMIUM_PLUS": "X Premium+",
}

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


def _decode_jwt_payload(token: str | None) -> dict:
    if not isinstance(token, str) or token.count(".") < 2:
        return {}
    try:
        seg = token.split(".")[1]
        seg += "=" * (-len(seg) % 4)
        data = json.loads(base64.urlsafe_b64decode(seg.encode("ascii")).decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _discover_xai_endpoints() -> tuple[str, str]:
    try:
        resp = requests.get(
            f"{XAI_ISSUER}/.well-known/openid-configuration",
            headers={"Accept": "application/json"},
            timeout=10, allow_redirects=False,
        )
        if resp.status_code == 200:
            doc = resp.json() or {}
            dev = doc.get("device_authorization_endpoint")
            tok = doc.get("token_endpoint")
            return (
                dev if isinstance(dev, str) and dev.startswith(XAI_ISSUER + "/") else XAI_DEVICE_ENDPOINT,
                tok if isinstance(tok, str) and tok.startswith(XAI_ISSUER + "/") else XAI_TOKEN_ENDPOINT,
            )
    except Exception:
        pass
    return XAI_DEVICE_ENDPOINT, XAI_TOKEN_ENDPOINT


class _GrokDeviceLogin:
    """内置 xAI OIDC Device Authorization 浏览器授权登录（无需安装外部 grok.exe）。"""

    def __init__(self, profile: Path | None) -> None:
        self.profile = profile
        self.cancelled = threading.Event()
        device_ep, token_ep = _discover_xai_endpoints()
        self.token_endpoint = token_ep
        try:
            resp = requests.post(
                device_ep, allow_redirects=False,
                data={
                    "client_id": XAI_CLIENT_ID,
                    "scope": "openid profile email offline_access grok-cli:access",
                },
                headers={"Accept": "application/json"},
                timeout=15,
            )
            resp.raise_for_status()
            body = resp.json() or {}
        except Exception as exc:
            raise RuntimeError(f"无法发起 xAI 浏览器登录，请检查网络或代理：{type(exc).__name__}") from None

        device_code = body.get("device_code")
        verify_url = body.get("verification_uri_complete") or body.get("verification_uri")
        if not isinstance(device_code, str) or not device_code or not isinstance(verify_url, str) or not verify_url.startswith(("https://auth.x.ai/", "https://accounts.x.ai/", "https://grok.com/", "https://x.ai/")):
            raise RuntimeError("xAI 授权服务未返回有效的浏览器登录链接，请稍后重试")

        self.device_code = device_code
        self.verify_url = verify_url
        self.interval = max(3.0, float(body.get("interval") or 5))
        expires_in = float(body.get("expires_in") or 600)
        self.deadline = time.monotonic() + min(max(expires_in, 60.0), 600.0)
        if not webbrowser.open(verify_url):
            raise RuntimeError("无法打开 xAI 授权页，请检查默认浏览器后重试。")

    def _save_tokens(self, body: dict) -> None:
        target = (self.profile / ".grok" / "auth.json") if self.profile is not None else auth_path()
        now = time.time()
        access = str(body["access_token"])
        entry: dict = {
            "key": access,
            "create_time": grok_session._rfc3339(now),
            "auth_mode": "oidc",
            "oidc_issuer": XAI_ISSUER,
            "oidc_client_id": XAI_CLIENT_ID,
        }
        refresh = body.get("refresh_token")
        if isinstance(refresh, str) and refresh:
            entry["refresh_token"] = refresh
        expires_in = body.get("expires_in")
        if isinstance(expires_in, (int, float)) and not isinstance(expires_in, bool):
            entry["expires_at"] = grok_session._rfc3339(now + float(expires_in))
        claims = _decode_jwt_payload(body.get("id_token")) or _decode_jwt_payload(access)
        if claims.get("email"):
            entry["email"] = str(claims["email"])
        if claims.get("given_name"):
            entry["first_name"] = str(claims["given_name"])
        if claims.get("family_name"):
            entry["last_name"] = str(claims["family_name"])
        if claims.get("preferred_username"):
            entry["username"] = str(claims["preferred_username"])

        with grok_session._AuthLock(target.with_name("auth.json.lock"), grok_session.LOCK_TIMEOUT):
            store: dict = {}
            if target.is_file():
                try:
                    loaded = read_session(target)
                    if isinstance(loaded, dict) and not isinstance(loaded.get("key"), str):
                        store = loaded
                except Exception as exc:
                    raise OSError("无法读取现有会话") from exc
            store[XAI_SCOPE] = entry
            grok_session._atomic_write(target, store)

    def terminate(self) -> None:
        self.cancelled.set()

    def wait(self) -> int:
        interval = self.interval
        consecutive_errors = 0
        while time.monotonic() < self.deadline:
            if self.cancelled.wait(min(interval, max(0.0, self.deadline - time.monotonic()))):
                return 1
            try:
                resp = requests.post(
                    self.token_endpoint, allow_redirects=False,
                    data={
                        "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                        "device_code": self.device_code,
                        "client_id": XAI_CLIENT_ID,
                    },
                    headers={"Accept": "application/json"},
                    timeout=15,
                )
                consecutive_errors = 0
            except Exception:
                consecutive_errors += 1
                if consecutive_errors >= 6:
                    return 1
                continue

            if self.cancelled.is_set():
                return 1
            if resp.status_code == 200:
                try:
                    body = resp.json() or {}
                except Exception:
                    return 1
                if isinstance(body.get("access_token"), str) and body["access_token"]:
                    self._save_tokens(body)
                    return 0
                return 1

            try:
                err = (resp.json() or {}).get("error")
            except Exception:
                err = ""
            if err == "authorization_pending":
                continue
            if err == "slow_down":
                interval = min(interval + 5.0, 20.0)
                continue
            if err in ("access_denied", "expired_token", "invalid_grant", "invalid_client"):
                return 1
        return 1


def start_login(profile: Path | None):
    exe = resolve_grok()
    if exe:
        return spawn_login([exe, "login"], profile, profile_env(profile) if profile is not None else None)
    return _GrokDeviceLogin(profile)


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
        "X-XAI-Token-Auth": "xai-grok-cli",
    }


def _billing_permission_denied(resp: requests.Response) -> bool:
    if resp.status_code != 403:
        return False
    try:
        body = resp.json()
    except ValueError:
        return False
    return isinstance(body, dict) and body.get("error") == "User does not have Grok Code CLI permission"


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
    profile = cfg.get("profile")
    if profile is not None:
        seal_session(profile / ".grok/auth.json")
    options = {"path": profile / ".grok/auth.json"} if profile is not None else {}
    try:
        token = grok_session.ensure_access_token(**options)
    except RenewError as err:
        return _from_renew(err)

    result = ProviderResult(id=ID, name=NAME, configured=True)
    headers = _headers(token)
    try:
        resp = requests.get(BILLING, headers=headers, timeout=25)
        if resp.status_code in (401, 403) and not _billing_permission_denied(resp):
            try:
                token = grok_session.ensure_access_token(rejected_key=token, **options)
            except RenewError as err:
                return _from_renew(err)
            headers = _headers(token)
            resp = requests.get(BILLING, headers=headers, timeout=25)
        if _billing_permission_denied(resp):
            result.error = "Grok 已登录，但当前授权缺少 Grok CLI 额度查询权限。请在「编辑配置」中重新授权。"
            result.action = "grok-login"
        elif resp.status_code == 401:
            result.error = "登录已失效，自动续期后仍然无法读取额度。请在「编辑配置」中重新登录。"
            result.action = "grok-login"
        elif _fill(result, resp, headers) is None:
            result.error = f"HTTP {resp.status_code}: {resp.text[:160]}"
    except RenewError as err:
        return _from_renew(err)
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    try:
        _, _, session = grok_session.read_choice(options.get("path"))
        if session:
            full_name = " ".join(str(session.get(key) or "") for key in ("first_name", "last_name")).strip()
            result.account = session.get("email") or session.get("username") or full_name
    except RenewError:
        pass
    result.fetched_at = time.time()
    return result
