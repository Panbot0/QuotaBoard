"""统一数据结构：所有 provider 都降维成同一个 ProviderResult。"""
from __future__ import annotations

import time
from dataclasses import dataclass, field


@dataclass
class ProviderResult:
    id: str
    name: str
    ok: bool = False
    configured: bool = True
    plan: str = ""
    account: str = ""
    windows: list[dict] = field(default_factory=list)   # {label, used, reset_at, note}
    balances: list[dict] = field(default_factory=list)  # {label, amount, currency, hint}
    metrics: list[dict] = field(default_factory=list)   # {label, value}
    note: str = ""
    error: str = ""
    action: str = ""
    fetched_at: float = 0.0

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "ok": self.ok,
            "configured": self.configured,
            "plan": self.plan,
            "account": self.account,
            "windows": self.windows,
            "balances": self.balances,
            "metrics": self.metrics,
            "note": self.note,
            "error": self.error,
            "action": self.action,
            "fetched_at": self.fetched_at or time.time(),
        }


def win(label: str, used: float | None, reset_at: float | None = None,
        note: str = "") -> dict:
    return {"label": label, "used": None if used is None else round(float(used), 1),
            "reset_at": reset_at, "note": note}


def bal(label: str, amount, currency: str = "", hint: str = "") -> dict:
    return {"label": label, "amount": str(amount), "currency": currency, "hint": hint}


def metric(label: str, value) -> dict:
    return {"label": label, "value": str(value)}


def need_config(res_id: str, res_name: str, what: str) -> ProviderResult:
    r = ProviderResult(id=res_id, name=res_name, configured=False, note=what)
    r.fetched_at = time.time()
    return r