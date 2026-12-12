"""DeepSeek 官方余额接口。"""
from __future__ import annotations

import time

import requests

from .. import config
from .base import ProviderResult, bal, need_config

ID = "deepseek"
NAME = "DeepSeek"
ENV = "DEEPSEEK_API_KEY"
URL = "https://api.deepseek.com/user/balance"


def fetch(cfg: dict) -> ProviderResult:
    key = (cfg["credentials"].get("deepseek_api_key") if "credentials" in cfg
           else config.get_secret("deepseek_api_key", ENV))
    if not key:
        return need_config(ID, NAME, "填入 DeepSeek API Key 后可查余额")
    r = ProviderResult(id=ID, name=NAME, configured=True)
    try:
        resp = requests.get(URL, headers={"Authorization": f"Bearer {key}",
                                          "Accept": "application/json"}, timeout=25)
        if resp.status_code == 401:
            r.error = "API Key 无效或已撤销"
            return r
        if resp.status_code != 200:
            r.error = f"HTTP {resp.status_code}: {resp.text[:160]}"
            return r
        d = resp.json()
        infos = d.get("balance_infos") or []
        if not infos:
            r.error = "接口返回里没有余额字段"
            return r
        for b in infos:
            r.balances.append(bal(f"账户余额（{b.get('currency', '')}）",
                                  b.get("total_balance", "0"),
                                  b.get("currency", ""),
                                  f"充值 {b.get('topped_up_balance', '?')} · 赠送 {b.get('granted_balance', '?')}"))
        r.plan = "按量付费"
        r.ok = bool(d.get("is_available", True))
        if not r.ok:
            r.error = "账户余额不足，接口标记为不可用"
        r.note = "DeepSeek 只提供余额，没有用量百分比接口"
    except Exception as e:
        r.error = f"{type(e).__name__}: {e}"
    r.fetched_at = time.time()
    return r