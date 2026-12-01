"""Grok（SuperGrok 订阅）：读本机 ~/.grok/auth.json，用 Grok CLI 同源计费接口。"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import time

import requests

from .base import ProviderResult, bal, metric, need_config, win

ID = "grok"
NAME = "Grok"
BILLING = "https://cli-chat-proxy.grok.com/v1/billing?format=credits"
SUBS = "https://grok.com/rest/subscriptions"

TIERS = {
    "SUBSCRIPTION_TIER_GROK_PRO": "SuperGrok",
    "SUBSCRIPTION_TIER_GROK_PRO_HEAVY": "SuperGrok Heavy",
    "SUBSCRIPTION_TIER_X_PREMIUM": "X Premium",
    "SUBSCRIPTION_TIER_X_PREMIUM_PLUS": "X Premium+",
}


def auth_path() -> pathlib.Path:
    home = os.environ.get("GROK_HOME")
    base = pathlib.Path(home) if home else pathlib.Path.home() / ".grok"
    return base / "auth.json"


def _epoch(iso: str | None) -> float | None:
    if not iso:
        return None
    try:
        s = iso.replace("Z", "+00:00")
        return dt.datetime.fromisoformat(s).timestamp()
    except Exception:
        return None


def _token() -> str | None:
    p = auth_path()
    if not p.exists():
        return None
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None
    for v in d.values():
        if isinstance(v, dict) and v.get("key"):
            return v["key"]
    return None


def fetch(cfg: dict) -> ProviderResult:
    tok = _token()
    if not tok:
        return need_config(ID, NAME, "未找到 ~/.grok/auth.json，请先运行 grok 登录")
    r = ProviderResult(id=ID, name=NAME, configured=True)
    h = {"Authorization": f"Bearer {tok}", "Accept": "application/json",
         "User-Agent": "grok-cli"}
    try:
        resp = requests.get(BILLING, headers=h, timeout=25)
        if resp.status_code in (401, 403):
            r.error = "登录令牌已过期，请在终端重新 grok 登录"
            r.fetched_at = time.time()
            return r
        if resp.status_code != 200:
            r.error = f"HTTP {resp.status_code}: {resp.text[:160]}"
            r.fetched_at = time.time()
            return r
        d = (resp.json() or {}).get("config") or {}

        period = d.get("currentPeriod") or {}
        ptype = period.get("type", "")
        plabel = {"USAGE_PERIOD_TYPE_WEEKLY": "本周", "USAGE_PERIOD_TYPE_MONTHLY": "本月"}.get(ptype, "本周期")
        end = _epoch(period.get("end") or d.get("billingPeriodEnd"))
        pct = d.get("creditUsagePercent")
        r.windows.append(win(plabel, pct, end,
                             "订阅额度按周期重置" if end else ""))

        for prod in d.get("productUsage") or []:
            r.metrics.append(metric(prod.get("product", "?"),
                                    f"{prod.get('usagePercent', 0):g}%"))

        pb = d.get("prepaidBalance")
        if isinstance(pb, dict) and float(pb.get("val") or 0) > 0:
            r.balances.append(bal("预付费余额", pb.get("val"), "USD"))

        # 订阅等级单独查，失败不影响余量
        try:
            s = requests.get(SUBS, headers=h, timeout=15)
            if s.status_code == 200:
                dom = (s.json() or {}).get("dominantPlan") or {}
                plan = dom.get("plan")
                subs = (s.json() or {}).get("subscriptions") or []
                tier = subs[0].get("tier") if subs else None
                r.plan = TIERS.get(tier or "", (plan or "").replace("super", "Super"))
                if not r.plan and tier:
                    r.plan = tier.replace("SUBSCRIPTION_TIER_", "").replace("_", " ").title()
        except Exception:
            pass
        if not r.plan:
            r.plan = "订阅"
        r.ok = True
    except Exception as e:
        r.error = f"{type(e).__name__}: {e}"
    r.fetched_at = time.time()
    return r