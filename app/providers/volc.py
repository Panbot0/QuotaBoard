"""火山引擎 / 方舟：订阅套餐额度（主）+ 账户余额与账单（辅）。

订阅走 Ark OpenAPI 的 GetAFPUsage（Agent Plan 个人版），返回 5 小时 / 周 / 月
三个窗口的「已用 / 总额 / 重置时间」，与控制台「我的套餐」同源；
余额和月度账单仍走 billing OpenAPI，作为次要信息。
"""
from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import json
import time
import urllib.parse

import requests

from .. import config
from .base import ProviderResult, metric, need_config, win

ID = "volc"
NAME = "火山引擎"

BILLING = ("billing.volcengineapi.com", "billing", "2022-01-01")
ARK = ("ark.cn-beijing.volcengineapi.com", "ark", "2024-01-01")

PLAN_TIER = {"small": "Small", "medium": "Medium", "large": "Large", "max": "Max"}


def _h(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _pe(s: str) -> str:
    return urllib.parse.quote(str(s), safe="-_.~")


def sign_request(action: str, body: dict, ak: str, sk: str,
                 region: str = "cn-beijing", session_token: str | None = None,
                 endpoint: tuple[str, str, str] = BILLING) -> tuple[str, dict]:
    host, service, version = endpoint
    now = dt.datetime.now(dt.timezone.utc)
    xdate = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = xdate[:8]
    payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False)
    body_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    query = "&".join(f"{_pe(k)}={_pe(v)}" for k, v in
                     sorted({"Action": action, "Version": version}.items()))

    headers = {
        "Content-Type": "application/json",
        "Host": host,
        "X-Content-Sha256": body_hash,
        "X-Date": xdate,
    }
    if session_token:
        headers["X-Security-Token"] = session_token

    signed = sorted(k.lower() for k in headers)
    canonical_headers = "".join(f"{k.lower()}:{headers[k].strip()}\n" for k in headers)
    canonical = "\n".join(["POST", "/", query, canonical_headers, ";".join(signed), body_hash])

    scope = f"{datestamp}/{region}/{service}/request"
    string_to_sign = "\n".join([
        "HMAC-SHA256", xdate, scope,
        hashlib.sha256(canonical.encode("utf-8")).hexdigest(),
    ])
    k = _h(sk.encode("utf-8"), datestamp)
    k = _h(k, region)
    k = _h(k, service)
    k = _h(k, "request")
    sig = hmac.new(k, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    headers["Authorization"] = (
        f"HMAC-SHA256 Credential={ak}/{scope}, "
        f"SignedHeaders={';'.join(signed)}, Signature={sig}"
    )
    return f"https://{host}/?{query}", {"headers": headers, "payload": payload}


def _call(action: str, body: dict, ak: str, sk: str, region: str,
          endpoint: tuple[str, str, str] = BILLING) -> dict:
    url, req = sign_request(action, body, ak, sk, region, endpoint=endpoint)
    resp = requests.post(url, headers=req["headers"], data=req["payload"].encode("utf-8"), timeout=30)
    try:
        data = resp.json()
    except Exception:
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:160]}")
    meta = data.get("ResponseMetadata") or {}
    err = meta.get("Error")
    if err:
        raise RuntimeError(f"{err.get('Code')}: {err.get('Message')}")
    if resp.status_code != 200 and not data.get("Result"):
        raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:160]}")
    return data.get("Result") or {}


def _pct(used, quota) -> float | None:
    try:
        q = float(quota or 0)
        u = float(used or 0)
    except (TypeError, ValueError):
        return None
    if q <= 0:
        return None
    return max(0.0, min(100.0, u / q * 100))


def _reset(bucket: dict) -> float | None:
    ms = bucket.get("ResetTime")
    try:
        ms = float(ms)
    except (TypeError, ValueError):
        return None
    if ms <= 0:                     # -1 表示该窗口当前没有生效额度
        return None
    return ms / 1000.0


def _subscription_windows(res: dict) -> list[dict]:
    """Agent Plan 的 5 小时 / 周 / 月窗口。近一天不是剩余额度，不展示。

    5 小时是滚动窗口：最近 5 小时没用过时后端返回 ResetTime=-1（窗口未开始），
    这时额度其实是满的，也照样展示，只是没有重置倒计时，标一句「窗口未开始计时」。
    """
    out = []
    for key, label in (("AFPFiveHour", "5 小时额度"),
                       ("AFPWeekly", "本周额度"),
                       ("AFPMonthly", "本月额度")):
        b = res.get(key)
        if not isinstance(b, dict):
            continue
        pct = _pct(b.get("Used"), b.get("Quota"))
        if pct is None:
            continue
        reset = _reset(b)
        if reset is None:
            if key == "AFPFiveHour" and pct <= 0.001:
                out.append(win(label, pct, None, "窗口未开始计时"))
            continue
        out.append(win(label, pct, reset))
    return out


def fetch(cfg: dict) -> ProviderResult:
    ak = config.get_secret("volc_ak", "VOLC_ACCESSKEY")
    sk = config.get_secret("volc_sk", "VOLC_SECRETKEY")
    region = (cfg.get("volc") or {}).get("region", "cn-beijing")
    if not ak or not sk:
        return need_config(ID, NAME, "填入只读 AccessKey/SecretKey 后可查套餐额度与余额")
    r = ProviderResult(id=ID, name=NAME, configured=True)
    notes: list[str] = []

    # ---------- 主：订阅套餐额度 ----------
    plan_res: dict = {}
    try:
        plan_res = _call("GetAFPUsage", {}, ak, sk, region, endpoint=ARK)
        windows = _subscription_windows(plan_res)
        tier = (plan_res.get("PlanType") or "").strip()
        if windows:
            r.windows = windows
            r.plan = "Agent Plan " + PLAN_TIER.get(tier.lower(), tier.title()) if tier else "Agent Plan"
    except Exception as e:
        notes.append(f"套餐额度接口未通：{str(e)[:120]}")

    # ---------- 辅：余额 + 当月账单 ----------
    try:
        res = _call("QueryBalanceAcct", {}, ak, sk, region)
        amt = res.get("AvailableBalance")
        cash = res.get("CashBalance")
        if amt is not None:
            hint = f"现金 {cash}" if cash is not None else ""
            if r.windows:
                r.metrics.append(metric("账户余额", f"{amt} CNY" + (f"（{hint}）" if hint else "")))
            else:
                from .base import bal
                r.balances.append(bal("账户可用余额", amt, "CNY", hint))
    except Exception as e:
        notes.append(f"余额接口未通：{str(e)[:80]}")

    period = dt.date.today().strftime("%Y-%m")
    try:
        bill = _call("ListBillOverviewByProd",
                     {"BillPeriod": period, "Limit": 50}, ak, sk, region)
        items = bill.get("List") or bill.get("Items") or []
        total = 0.0
        rows = []
        for it in items:
            try:
                v = float(it.get("PretaxAmount") or it.get("PayableAmount") or 0)
            except Exception:
                v = 0.0
            total += v
            if v > 0:
                rows.append((it.get("Product") or it.get("ProductName") or "?", v))
        if items:
            r.metrics.append(metric(f"{period} 消费", f"{total:.2f} CNY"))
        if not r.windows:
            r.plan = r.plan or "按量付费"
            for name, v in sorted(rows, key=lambda x: -x[1])[:3]:
                r.metrics.append(metric(f"　{name}", f"{v:.2f} CNY"))
    except Exception as e:
        notes.append(f"账单接口未通：{str(e)[:80]}")

    if r.windows:
        r.note = "订阅套餐额度（Agent Plan，与方舟控制台同源）"
    if notes:
        r.note = (r.note + " · " if r.note else "") + " · ".join(notes)
    r.ok = bool(r.windows or r.balances or r.metrics)
    if not r.ok:
        r.error = "接口通了但没有返回套餐、余额或账单数据"
    r.fetched_at = time.time()
    return r