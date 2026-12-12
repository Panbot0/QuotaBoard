"""火山方舟个人套餐额度、账户余额与账单。"""
from __future__ import annotations

import datetime as dt
from decimal import Decimal, InvalidOperation
import hashlib
import hmac
import json
import time
import urllib.parse

import requests

from .. import config
from .base import ProviderResult, bal, metric, need_config, win

ID = "volc"
NAME = "火山引擎"

BILLING = ("billing.volcengineapi.com", "billing", "2022-01-01")
ARK = ("ark.cn-beijing.volcengineapi.com", "ark", "2024-01-01")
ARK_OPEN = ("open.volcengineapi.com", "ark", "2024-01-01")
STS = ("sts.volcengineapi.com", "sts", "2018-01-01")
IAM = ("iam.volcengineapi.com", "iam", "2018-01-01")

PLAN_TIER = {"small": "Small", "medium": "Medium", "large": "Large", "max": "Max"}


def _h(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _pe(s: str) -> str:
    return urllib.parse.quote(str(s), safe="-_.~")


def sign_request(action: str, body: dict, ak: str, sk: str,
                 region: str = "cn-beijing", session_token: str | None = None,
                 endpoint: tuple[str, str, str] = BILLING, method: str = "POST") -> tuple[str, dict]:
    host, service, version = endpoint
    now = dt.datetime.now(dt.timezone.utc)
    xdate = now.strftime("%Y%m%dT%H%M%SZ")
    datestamp = xdate[:8]
    payload = json.dumps(body, separators=(",", ":"), ensure_ascii=False) if method == "POST" else ""
    body_hash = hashlib.sha256(payload.encode("utf-8")).hexdigest()

    query_fields = {**(body if method == "GET" else {}), "Action": action, "Version": version}
    query = "&".join(f"{_pe(k)}={_pe(v)}" for k, v in sorted(query_fields.items()))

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
    canonical = "\n".join([method, "/", query, canonical_headers, ";".join(signed), body_hash])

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
    if endpoint in (STS, IAM):
        url, req = sign_request(action, body, ak, sk, region, endpoint=endpoint, method="GET")
        resp = requests.get(url, headers=req["headers"], timeout=5)
    else:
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


def account_name(ak: str, sk: str) -> str:
    try:
        identity = _call("GetCallerIdentity", {}, ak, sk, "cn-beijing", endpoint=STS)
    except (requests.RequestException, RuntimeError):
        return ""
    trn = identity.get("Trn") or ""
    if ":user/" not in trn:
        account_id = identity.get("AccountId")
        return f"账号 ID {account_id}" if account_id else ""
    username = trn.rsplit(":user/", 1)[1]
    try:
        details = _call("GetUser", {"UserName": username}, ak, sk, "cn-beijing", endpoint=IAM)
    except (requests.RequestException, RuntimeError):
        return username
    user = details.get("User") or {}
    return user.get("Email") or user.get("UserName") or username


def _decimal(value) -> Decimal | None:
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _reset(value, divisor: int) -> float | None:
    stamp = _decimal(value)
    return float(stamp / divisor) if stamp is not None and stamp > 0 else None


def _window(label: str, used: Decimal, reset_at: float | None, note: str = "") -> dict:
    window = win(label, 0, reset_at, note)
    window["used"] = round(float(used), 2)
    return window


def _subscription_windows(result: dict) -> list[dict]:
    windows = []
    for key, label in (("AFPFiveHour", "5 小时额度"),
                       ("AFPWeekly", "本周额度"), ("AFPMonthly", "本月额度")):
        bucket = result.get(key)
        if not isinstance(bucket, dict):
            continue
        quota, used = _decimal(bucket.get("Quota")), _decimal(bucket.get("Used"))
        if quota is None or quota <= 0 or used is None or used < 0:
            continue
        reset = _reset(bucket.get("ResetTime"), 1000)
        note = "窗口未开始计时" if not reset and key == "AFPFiveHour" and used == 0 else ""
        remaining = max(Decimal(0), quota - used)
        window = _window(label, min(Decimal(100), used * 100 / quota), reset, note)
        window.update(available_afp=f"{remaining:f}", quota_afp=f"{quota:f}")
        windows.append(window)
    return windows


def _coding_windows(result: dict) -> list[dict]:
    periods = result.get("QuotaUsage")
    if not isinstance(periods, list):
        return []
    by_level = {item.get("Level"): item for item in periods if isinstance(item, dict)
                and isinstance(item.get("Level"), str)}
    windows = []
    for key, label in (("session", "5 小时额度"), ("weekly", "本周额度"), ("monthly", "本月额度")):
        row = by_level.get(key, {})
        used = _decimal(row.get("Percent"))
        if used is None or used < 0:
            continue
        reset = _reset(row.get("ResetTimestamp"), 1)
        note = "窗口未开始计时" if not reset and key == "session" and used == 0 else ""
        windows.append(_window(label, min(Decimal(100), used), reset, note))
    return windows


def fetch(cfg: dict) -> ProviderResult:
    if "credentials" in cfg:
        ak = cfg["credentials"].get("volc_ak")
        sk = cfg["credentials"].get("volc_sk")
    else:
        ak = config.get_secret("volc_ak", "VOLC_ACCESSKEY")
        sk = config.get_secret("volc_sk", "VOLC_SECRETKEY")
    region = (cfg.get("volc") or {}).get("region", "cn-beijing")
    if not ak or not sk:
        return need_config(ID, NAME, "填入只读 AccessKey/SecretKey 后可查套餐额度与余额")
    r = ProviderResult(id=ID, name=NAME, configured=True)
    notes: list[str] = []

    # 两个产品按同一对 AK/SK 分别查询，缺少一个订阅时另一个仍可显示。
    try:
        agent = _call("GetAFPUsage", {}, ak, sk, "cn-beijing", endpoint=ARK)
        r.windows = _subscription_windows(agent)
        tier = agent.get("PlanType") or ""
        if isinstance(tier, str) and tier.lower() in PLAN_TIER:
            r.plan = f"Agent Plan {PLAN_TIER[tier.lower()]}"
        elif r.windows:
            r.plan = "Agent Plan"
    except (requests.RequestException, RuntimeError):
        notes.append("Agent Plan 额度暂未查到")

    try:
        coding = _call("GetCodingPlanUsage", {}, ak, sk, "cn-beijing", endpoint=ARK_OPEN)
        coding_windows = _coding_windows(coding)
        if coding_windows:
            r.coding_plan = {"plan": "Coding Plan", "windows": coding_windows}
    except (requests.RequestException, RuntimeError):
        notes.append("Coding Plan 额度暂未查到")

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
                r.balances.append(bal("账户可用余额", amt, "CNY", hint))
    except Exception as e:
        notes.append(f"余额接口未通：{str(e)[:80]}")

    if not r.plan and not r.coding_plan:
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
            r.plan = "按量付费"
            for name, v in sorted(rows, key=lambda x: -x[1])[:3]:
                r.metrics.append(metric(f"　{name}", f"{v:.2f} CNY"))
        except Exception as e:
            notes.append(f"账单接口未通：{str(e)[:80]}")
    if notes:
        r.note = " · ".join(notes)
    r.ok = bool(r.windows or r.coding_plan or r.balances or r.metrics)
    if not r.ok:
        r.error = "接口通了但没有返回套餐、余额或账单数据"
    r.account = account_name(ak, sk)
    r.fetched_at = time.time()
    return r
