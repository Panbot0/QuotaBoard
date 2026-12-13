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

EXACT_EN = {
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
    "填入 DeepSeek API Key 后可查余额": "Enter your DeepSeek API Key to fetch balance.",
    "填入只读 AccessKey/SecretKey 后可查套餐额度与余额": "Enter read-only AccessKey & SecretKey to fetch plan quota and balance.",
    "API Key 无效或已撤销": "API Key is invalid or revoked.",
    "账户余额不足，接口标记为不可用": "Insufficient account balance.",
    "接口返回里没有余额字段": "No balance field returned by API.",
    "还没有 Codex 会话，请打开「编辑配置」登录": "No Codex session yet. Open Edit to sign in.",
    "令牌已过期，请在「编辑配置」中重新登录": "Session token expired. Please sign in again in Edit.",
    "当前窗口已用满，等重置或换模型": "Current window exhausted. Wait for reset or switch models.",
    "请在「编辑配置」中用 Google 账号登录": "Sign in with your Google account in Edit.",
    "请先安装 Antigravity CLI 1.5.22 或更新版本": "Install Antigravity CLI 1.5.22 or newer first.",
    "未找到 Antigravity CLI，请安装 1.5.22 或更新版本": "Antigravity CLI not found. Install version 1.5.22 or newer.",
    "更新清单无效，已停止更新": "Invalid update manifest. Update stopped.",
    "无法识别 GitHub 最新发行版本": "Could not identify the latest GitHub release.",
    "请将 Antigravity CLI 更新到 1.5.22 或更新版本": "Update Antigravity CLI to 1.5.22 or newer.",
    "Antigravity CLI 查询超时": "Antigravity CLI request timed out.",
    "Antigravity CLI 没有返回 Gemini 额度": "Antigravity CLI returned no Gemini quota.",
    "Antigravity CLI 没有返回有效的额度数据": "Antigravity CLI returned invalid quota data.",
    "无法启动 Antigravity CLI": "Unable to launch Antigravity CLI.",
    "还没有 Grok 登录": "No Grok session found. Open Edit to sign in.",
    "还没有 Grok 会话，请打开「编辑配置」登录": "No Grok session yet. Open Edit to sign in.",
    "登录已过期": "Session expired.",
    "登录已失效，自动续期后仍然无法读取额度。请在「编辑配置」中重新登录。": "Session expired and auto-renewal failed. Please sign in again in Edit.",
    "Grok 已登录，但当前授权缺少 Grok CLI 额度查询权限。请在「编辑配置」中重新授权。": "Signed in to Grok. This authorization lacks Grok CLI quota access. Please authorize again in Edit.",
    "登录已失效，自动续期被拒绝。请在「编辑配置」中重新登录，并在浏览器完成授权。": "Session expired; renewal was rejected. Sign in again in Edit.",
    "当前账号没有可显示的订阅额度或免费额度。": "No active subscription or free-tier quota found for this account.",
    "百炼 CLI 将使用 Token Plan profile 查询额度。": "Bailian CLI will query quota using the Token Plan profile.",
    "请先安装或更新百炼 CLI（npm i -g bailian-cli）。": "Install or update Bailian CLI first (npm i -g bailian-cli).",
    "Agent Plan 额度暂未查到": "Agent Plan quota unavailable.",
    "Coding Plan 额度暂未查到": "Coding Plan quota unavailable.",
    "接口通了但没有返回套餐、余额或账单数据": "Connected, but no plan, balance, or billing data was returned.",
    "GitHub 请求频率受限，请稍后再试": "GitHub rate limit reached. Please try again later.",
    "检查更新失败，请检查网络连接": "Update check failed. Please check your network connection.",
    "当前已是最新版本": "You are already on the latest version.",
    "该版本未提供可自动下载的 Windows 安装包": "No downloadable Windows package was found in this release.",
    "源码开发模式不支持自动覆盖安装，请前往 GitHub Release 下载": "Auto-install is only available in the packaged exe. Download from GitHub Releases.",
    "更新包中未找到 QuotaBoard.exe": "QuotaBoard.exe was not found inside the update archive.",
    "下载的安装文件校验失败，请重试": "Downloaded package verification failed. Please retry.",
    "下载重定向地址不受信任": "Download redirect host is not trusted.",
    "在「编辑配置」中点击「重新登录 / 更换账号」，用阿里云账号完成控制台网页授权；百炼 CLI 将使用 Token Plan profile 查询额度。": "In Edit, choose “Sign In Again / Switch Account” and authorize Alibaba Cloud in your browser. Bailian CLI checks quota using the Token Plan profile.",
    "模型": "Model",
    "暂时无法读取百炼登录状态": "Unable to check your Bailian sign-in status.",
    "没找到 bl 命令，先执行 npm install -g bailian-cli": "Bailian CLI not found. Run npm install -g bailian-cli first.",
    "没找到 bl 命令，请先运行 npm i -g bailian-cli": "Bailian CLI not found. Run npm i -g bailian-cli first.",
    "auth.json 里没有 access_token（当前是 API Key 模式）": "Codex is using an API key. Sign in to ChatGPT to check subscription usage.",
    "无法读取登录凭据，请检查当前用户权限": "Cannot read sign-in credentials. Check your Windows account permissions.",
    "请先安装 Codex CLI，并将 codex 加入 PATH": "Install Codex CLI and add codex to PATH.",
    "无法读取此账号的本地凭据": "Cannot read the local credentials for this account.",
    "xAI 授权服务未返回有效的浏览器登录链接，请稍后重试": "xAI did not return a valid sign-in link. Try again later.",
    "无法打开 xAI 授权页，请检查默认浏览器后重试。": "Cannot open the xAI authorization page. Check your default browser and try again.",
    "无法读取现有会话": "Cannot read the current session.",
    "Grok 正在更新登录，这次没有重复续期，以免把会话弄失效。请稍后再点「刷新」，或在「编辑配置」中重新登录。": "Grok is already renewing this session. Refresh later or sign in again in Edit.",
    "Grok 登录文件无法识别，请在「编辑配置」中重新登录。": "Unrecognized Grok sign-in file. Sign in again in Edit.",
    "Grok 登录文件里没有可用的会话。请在「编辑配置」中重新登录。": "No usable Grok session. Sign in again in Edit.",
    "不受信任的登录签发方，请重新登录。": "Untrusted sign-in issuer. Sign in again.",
    "令牌地址与签发方不匹配，已停止续期。": "The token endpoint does not match the issuer. Renewal stopped.",
    "登录令牌已过期，而且这次会话不能自动续期。请在「编辑配置」中重新登录。": "This session expired and cannot be renewed. Sign in again in Edit.",
    "登录令牌续期没有成功。请稍后再点「刷新」，或在「编辑配置」中重新登录。": "Session renewal failed. Refresh later or sign in again in Edit.",
    "登录令牌需要续期，但暂时连不上签发方。请稍后再点「刷新」，或在「编辑配置」中重新登录。": "Cannot reach the sign-in service to renew this session. Refresh later or sign in again in Edit.",
    "读取 Grok 登录文件失败，请在「编辑配置」中重新登录。": "Cannot read the Grok sign-in file. Sign in again in Edit.",
    "找不到这个账号": "Account not found.",
    "请选择提供商": "Choose a provider.",
    "请填写有效的火山引擎地域": "Enter a valid Volcengine region.",
    "账号的提供商无法更改": "The provider for an existing account cannot be changed.",
    "凭据字段无效": "Invalid credential fields.",
    "请填写该提供商需要的全部凭据": "Enter all credentials required by this provider.",
    "请先结束此账号的登录再移除卡片": "Finish or cancel sign-in before removing this card.",
    "请在编辑配置中填写凭据": "Enter your credentials in Edit.",
    "此登录流程不支持取消": "This sign-in process cannot be canceled.",
    "不支持的语言选项": "Unsupported language.",
    "正在检查更新，请稍后再试": "An update check is in progress. Try again shortly.",
    "发行签名验证失败，已停止更新": "Release signature verification failed. Update stopped.",
    "下载文件超出发行包大小": "The download exceeds the expected package size.",
    "下载重定向次数过多": "Too many redirects while downloading the update.",
    "发行包 SHA-256 或大小校验失败": "The downloaded file failed SHA-256 or size verification.",
    "更新包必须包含唯一的 QuotaBoard.exe": "The update archive must contain exactly one QuotaBoard.exe.",
    "更新助手未就绪（启动超时），应用将保持运行": "The update helper timed out. QuotaBoard will stay open.",
    "密钥库格式异常，原文件已保留": "Invalid credential store. The original file was preserved.",
    "密钥库无法解密，原文件已保留": "Cannot decrypt the credential store. The original file was preserved.",
    "密钥库已变化，请重新启动": "The credential store changed. Restart QuotaBoard.",
    "加密校验失败": "Encryption verification failed.",
    "本机账号": "Local account"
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
    if s in EXACT_EN:
        return EXACT_EN[s]

    install = "请先安装或更新百炼 CLI（npm i -g bailian-cli）。"
    if s.startswith(install):
        return EXACT_EN[install] + " " + tr_text(s[len(install):], lang)
    if s.startswith("暂未查到 ") or s.startswith("未能读取 "):
        items = s.split(" ", 1)[1].split("。", 1)[0]
        names = ", ".join(EXACT_EN.get(x, x) for x in items.split("、"))
        if s.startswith("暂未查到 "):
            return f"Temporarily unavailable: {names}"
        return f"Could not load {names}. Refresh later or check the Bailian console."
    m = re.fullmatch(r"Token Plan · (\d+) (小时|天|周|月)", s)
    if m:
        unit = {"小时": "hour", "天": "day", "周": "week", "月": "month"}[m[2]]
        return f"Token Plan · {m[1]} {unit}" + ("" if m[1] == "1" else "s")
    m = re.fullmatch(r"Antigravity CLI 查询失败（退出码 (-?\d+)）", s)
    if m:
        return f"Antigravity CLI query failed (exit code {m[1]})."
    for prefix, label in (("余额接口未通：", "Balance unavailable"),
                          ("账单接口未通：", "Billing unavailable")):
        if s.startswith(prefix):
            return f"{label}: {s[len(prefix):]}"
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
    m = re.fullmatch(r"本周\s*(\d+(?:\.\d+)?%)", s)
    if m:
        return f"Weekly {m[1]}"
    m = re.fullmatch(r"剩\s*(\d+(?:\.\d+)?)%(?:\s*·\s*(.+?)\s*到期)?", s)
    if m:
        return f"{m[1]}% left" + (f" · Exp {m[2]}" if m[2] else "")
    if " · " in s:
        return " · ".join(tr_text(part, lang) for part in s.split(" · "))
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
