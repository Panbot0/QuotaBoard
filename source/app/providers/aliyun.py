"""通过官方百炼 CLI 的控制台会话读取 Token Plan、Coding Plan 和免费额度。"""
from __future__ import annotations

import json
import math
import os
import re
from pathlib import Path
import shutil
import subprocess
import sys
import time

from ..accounts import profile_env, secure_profile, spawn_login
from .base import ProviderResult, metric, need_config, win

ID = "aliyun"
NAME = "阿里百炼"
TIMEOUT = 45

_CREATE_NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0
_cmd_cache: list[str] | None = None


# ---------------------------------------------------------------- CLI 启动方式
def _resolve_cmd() -> list[str] | None:
    """找到可执行的 bl。Windows 上是 npm 的 bl.cmd shim，兜底直连 node + dist。"""
    global _cmd_cache
    if _cmd_cache:
        return _cmd_cache

    env = os.environ.get("BAILIAN_CLI_BIN")
    if env and os.path.exists(env):
        _cmd_cache = [env]
        return _cmd_cache

    if sys.platform == "win32":
        for name in ("bl.cmd", "bl.exe"):
            p = shutil.which(name)
            if p:
                _cmd_cache = [p]
                return _cmd_cache
        # 兜底：npm 全局目录下的 dist 入口，用 node 直接跑
        node = shutil.which("node")
        appdata = os.environ.get("APPDATA")
        if node and appdata:
            entry = os.path.join(appdata, "npm", "node_modules", "bailian-cli", "dist", "bailian.mjs")
            if os.path.exists(entry):
                _cmd_cache = [node, entry]
                return _cmd_cache
    else:
        p = shutil.which("bl")
        if p:
            _cmd_cache = [p]
            return _cmd_cache
    return None


def _cli_env(profile: Path | None) -> dict:
    if profile is not None:
        secure_profile(profile)
    env = profile_env(profile) if profile is not None else dict(os.environ)
    env.update(BAILIAN_CALLER_TYPE="script", BAILIAN_CALLER_NAME="quotaboard")
    return env


def _run(args: list[str], profile: Path | None = None,
         config_name: str | None = None) -> tuple[int, str, str]:
    base = _resolve_cmd()
    if not base:
        raise RuntimeError("没找到 bl 命令，先执行 npm install -g bailian-cli")
    cmd = base + (["--config", config_name] if config_name else []) + args
    if sys.platform == "win32" and base[0].lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c"] + cmd
    if profile is not None:
        profile.mkdir(parents=True, exist_ok=True)
    p = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT, cwd=profile,
                       env=_cli_env(profile),
                       creationflags=_CREATE_NO_WINDOW)
    out = (p.stdout or b"").decode("utf-8", "replace")
    err = (p.stderr or b"").decode("utf-8", "replace")
    return p.returncode, out, err


def _json_of(text: str):
    """CLI 偶尔会在 JSON 前后带提示行，截出第一个完整 JSON。"""
    t = text.strip()
    if not t:
        raise ValueError("CLI 没有输出")
    try:
        return json.loads(t)
    except Exception:
        pass
    for i, ch in enumerate(t):
        if ch in "{[":
            for j in range(len(t), i, -1):
                if t[j - 1] in "}]":
                    try:
                        return json.loads(t[i:j])
                    except Exception:
                        continue
            break
    raise ValueError(f"不是 JSON：{t[:120]}")


def cli_json(*args: str, profile: Path | None = None,
             config_name: str | None = None):
    code, out, err = _run(list(args) + ["--output", "json"], profile, config_name)
    if code != 0:
        raise RuntimeError((err or out).strip() or f"bl 退出码 {code}")
    value = _json_of(out)
    if not isinstance(value, dict):
        raise ValueError("bl 没有返回预期的 JSON 对象")
    return value


def start_login(profile: Path | None):
    base = _resolve_cmd()
    if not base:
        raise RuntimeError("没找到 bl 命令，请先运行 npm i -g bailian-cli")
    cmd = base + ["--config", "token-plan", "auth", "login", "--console"]
    if sys.platform == "win32" and base[0].lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c"] + cmd
    return spawn_login(cmd, profile, _cli_env(profile))


_TOKEN_FIELDS = re.compile(r"per(\d+)(Hour|Day|Week|Month)Percentage")
_PERIODS = {"Hour": (1, "小时"), "Day": (24, "天"), "Week": (168, "周"), "Month": (720, "月")}
_CODING_WINDOWS = (("per5Hour", "5 小时"), ("perWeek", "本周"), ("perBillMonth", "本月"))
_LOGIN_HELP = ("在「编辑配置」中点击「重新登录 / 更换账号」，用阿里云账号完成控制台网页授权；"
               "百炼 CLI 将使用 Token Plan profile 查询额度。")


def _console_config(profile: Path | None) -> str | None:
    """优先使用 Token Plan profile，兼容旧账号的 default profile。"""
    failed = False
    for name in ("token-plan", "default"):
        try:
            auth = cli_json("auth", "status", profile=profile, config_name=name)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired):
            failed = True
            continue
        if auth.get("console"):
            return name
    if failed:
        raise RuntimeError("暂时无法读取百炼登录状态")
    return None


def _needs_console_login(exc: BaseException) -> bool:
    """判断 usage 失败是否只是控制台会话过期。"""
    text = str(exc).lower()
    return any(marker in text for marker in (
        "console session", "console access token", "not logged in",
    ))


def _number(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and not isinstance(value, bool) else None


def _window(label: str, ratio, reset_ms) -> dict | None:
    used = _number(ratio)
    if used is None or used < 0:
        return None
    reset = _number(reset_ms)
    return win(label, min(used * 100, 100), reset / 1000 if reset and reset > 0 else None)


def _token_windows(data: dict) -> list[dict]:
    if data.get("hasQuotaData") is False:
        return []
    windows = []
    for field, value in data.items():
        match = _TOKEN_FIELDS.fullmatch(field)
        if not match:
            continue
        count, unit = match.groups()
        hours, label = _PERIODS[unit]
        prefix = field.removesuffix("Percentage")
        if window := _window(f"Token Plan · {count} {label}", value, data.get(prefix + "ResetTime")):
            windows.append((int(count) * hours, window))
    return [window for _, window in sorted(windows, key=lambda entry: entry[0])]


def _coding_windows(data: dict) -> list[dict]:
    windows = []
    for key, label in _CODING_WINDOWS:
        period = data.get(key)
        if isinstance(period, dict):
            window = _window(f"Coding Plan · {label}", period.get("percentage"), period.get("resetTime"))
            if window:
                windows.append(window)
    return windows


def _add_free_tier(result: ProviderResult, summary: dict) -> None:
    models = summary.get("freeTier") or []
    if not models:
        return
    usage = [(percent, model) for model in models if isinstance(model, dict)
             and (percent := _number(model.get("remainingPercent"))) is not None and percent < 100]
    result.metrics.append(metric("免费额度模型", f"{len(models)} 个"))
    result.metrics.append(metric("其中已动用", f"{len(usage)} 个"))
    for percent, model in sorted(usage, key=lambda entry: entry[0])[:3]:
        expires = model.get("expires")
        note = f" · {expires} 到期" if expires and expires != "2099-01-01" else ""
        result.metrics.append(metric(model.get("model") or "模型", f"剩 {percent:g}%{note}"))


def fetch(cfg: dict) -> ProviderResult:
    if not _resolve_cmd():
        return need_config(ID, NAME, "请先安装或更新百炼 CLI（npm i -g bailian-cli）。" + _LOGIN_HELP)

    profile = cfg.get("profile")
    result = ProviderResult(id=ID, name=NAME)
    data: dict[str, dict] = {}
    failed: list[str] = []
    auth_failures = 0
    config_name = "token-plan"
    console_checked = False
    queries = (("token-plan", "Token Plan"), ("coding-plan", "Coding Plan"), ("summary", "免费额度"))
    for command, label in queries:
        try:
            data[command] = cli_json("usage", command, profile=profile,
                                     config_name=config_name)
        except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
            failed.append(label)
            auth_failure = _needs_console_login(exc)
            if not data and not console_checked:
                previous_config = config_name
                try:
                    selected_config = _console_config(profile)
                except RuntimeError:
                    selected_config = previous_config
                console_checked = True
                if not selected_config:
                    return need_config(ID, NAME, _LOGIN_HELP)
                config_name = selected_config
                if config_name != previous_config:
                    try:
                        data[command] = cli_json("usage", command, profile=profile,
                                                 config_name=config_name)
                        failed.pop()
                        continue
                    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as retry_exc:
                        auth_failure = _needs_console_login(retry_exc)
            auth_failures += int(auth_failure)

    if not data and failed and auth_failures == len(failed):
        return need_config(ID, NAME, _LOGIN_HELP)

    token = _token_windows(data.get("token-plan", {}))
    coding = _coding_windows(data.get("coding-plan", {}))
    result.windows = token + coding
    _add_free_tier(result, data.get("summary", {}))
    result.plan = " · ".join(name for name, windows in (("Token Plan", token), ("Coding Plan", coding)) if windows)
    result.ok = bool(result.windows or result.metrics)
    if failed:
        if result.ok:
            result.note = "暂未查到 " + "、".join(failed)
        else:
            result.error = "未能读取 " + "、".join(failed) + "。请稍后刷新，或到百炼控制台查看。"
    elif not result.ok:
        result.note = "当前账号没有可显示的订阅额度或免费额度。"
        result.ok = True
    result.fetched_at = time.time()
    return result
