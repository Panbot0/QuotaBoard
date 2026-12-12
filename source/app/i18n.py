"""轻量中英文本地化工具（托盘、桌面挂件与动态字段共用）。"""
from __future__ import annotations

import re
import time

SUPPORTED_LANGS = ("zh", "en")


def norm_lang(value: str | None) -> str:
    return "en" if str(value or "").strip().lower().startswith("en") else "zh"


TRAY_STRINGS = {
    "zh": {
        "title": "额度看板",
        "open": "打开看板",
        "refresh": "刷新全部",
        "autostart": "开机自启",
        "quit": "退出",
    },
    "en": {
        "title": "QuotaBoard",
        "open": "Open Dashboard",
        "refresh": "Refresh All",
        "autostart": "Launch at Startup",
        "quit": "Quit",
    },
}

PROVIDER_NAMES_EN = {
    "codex": "Codex",
    "grok": "Grok",
    "gemini": "Gemini",
    "deepseek": "DeepSeek",
    "volc": "Volcengine",
    "aliyun": "Alibaba Bailian",
}

_EXACT_EN = {
    "5 小时": "5 Hours",
    "2 小时": "2 Hours",
    "7 天": "7 Days",
    "7 天窗口": "7-Day Window",
    "5 小时额度": "5-Hour Quota",
    "本周额度": "Weekly Quota",
    "本月额度": "Monthly Quota",
    "本周": "Weekly",
    "本月": "Monthly",
    "本周期": "Current Cycle",
    "窗口": "Window",
    "额度": "Quota",
    "按量付费": "Pay-as-you-go",
    "订阅": "Subscription",
    "免费额度": "Free Tier",
    "预付费余额": "Prepaid Balance",
    "账户余额": "Account Balance",
    "账户可用余额": "Available Balance",
    "额外额度（credits）": "Extra Credits",
    "额度重置券": "Reset Passes",
    "免费额度模型": "Free-Tier Models",
    "其中已动用": "Active Models",
    "Claude / GPT 模型": "Claude / GPT Models",
    "窗口未开始计时": "Window not started",
    "订阅额度按周期重置": "Resets each billing cycle",
    "暂无数据": "No data yet",
    "DeepSeek 只提供余额，没有用量百分比接口": "DeepSeek provides balance data only; percentage quota API is unavailable.",
    "火山引擎": "Volcengine",
    "阿里百炼": "Alibaba Bailian",
}


def tray_labels(lang: str | None) -> dict[str, str]:
    return TRAY_STRINGS[norm_lang(lang)]


def tr_provider(pid: str, fallback: str, lang: str | None) -> str:
    if norm_lang(lang) == "en":
        return PROVIDER_NAMES_EN.get(pid, fallback)
    return fallback


def tr_text(text: str | None, lang: str | None) -> str:
    if not text or norm_lang(lang) != "en":
        return str(text or "")
    s = str(text)
    if s in _EXACT_EN:
        return _EXACT_EN[s]

    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*小时窗口", s)
    if m:
        return f"{m.group(1)}-Hour Window"
    m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*小时", s)
    if m:
        return f"{m.group(1)} Hours"
    m = re.fullmatch(r"(\d+)\s*分钟窗口", s)
    if m:
        return f"{m.group(1)}-Min Window"
    m = re.fullmatch(r"(\d+)\s*小时一个周期", s)
    if m:
        return f"Resets every {m.group(1)}h"
    m = re.fullmatch(r"账户余额（([^）]+)）", s)
    if m:
        return f"Account Balance ({m.group(1)})"
    m = re.fullmatch(r"(\d+)\s*个", s)
    if m:
        return m.group(1)
    m = re.fullmatch(r"(\d+)\s*张", s)
    if m:
        return m.group(1)
    m = re.fullmatch(r"含赠金\s*(.+)", s)
    if m:
        return f"Incl. bonus {m.group(1)}"
    m = re.fullmatch(r"充值\s*(.+?)\s*·\s*赠送\s*(.+)", s)
    if m:
        return f"Top-up {m.group(1)} · Bonus {m.group(2)}"
    m = re.fullmatch(r"现金\s*(.+)", s)
    if m:
        return f"Cash {m.group(1)}"
    m = re.fullmatch(r"剩余\s*(\d+(?:\.\d+)?)%", s)
    if m:
        return f"{m.group(1)}% left"
    m = re.fullmatch(r"(\d{4}-\d{2})\s*消费", s)
    if m:
        return f"{m.group(1)} Spend"
    return s


def fmt_left_short(ts: float | None, lang: str | None) -> str:
    if not ts:
        return ""
    d = ts - time.time()
    en = norm_lang(lang) == "en"
    if d <= 0:
        return "Reset" if en else "已重置"
    h = int(d // 3600)
    m = int((d % 3600) // 60)
    if h >= 24:
        return f"{h // 24}d {h % 24}h" if en else f"{h // 24}天{h % 24}小时"
    if h >= 1:
        return f"{h}h {m:02d}m" if en else f"{h}小时{m:02d}分"
    return f"{max(1, m)}m" if en else f"{max(1, m)}分"
