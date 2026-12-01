"""阿里云百炼：通过官方百炼 CLI（bl）读用量，无需 AccessKey。

用到的命令（均为官方文档给出的 Console 侧能力）：
  bl usage token-plan --output json   本月 Token Plan 已用比例 + 重置时间
  bl usage summary   --output json    免费额度（逐模型）+ 近期用量概览

鉴权由 CLI 自己维护（~/.bailian/config.json），本适配器只读不写、不回显任何凭据。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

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


def _run(args: list[str]) -> tuple[int, str, str]:
    base = _resolve_cmd()
    if not base:
        raise RuntimeError("没找到 bl 命令，先执行 npm install -g bailian-cli")
    cmd = base + args
    if sys.platform == "win32" and base[0].lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c"] + cmd
    p = subprocess.run(cmd, capture_output=True, timeout=TIMEOUT,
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


def cli_json(*args: str):
    code, out, err = _run(list(args) + ["--output", "json"])
    if code != 0 and not out.strip():
        raise RuntimeError((err or "").strip()[:200] or f"bl 退出码 {code}")
    return _json_of(out)


def status() -> dict:
    """给设置面板用：装没装、什么版本、登录没登录。不回显完整凭据。"""
    info = {"installed": False, "version": "", "authenticated": False}
    cmd = _resolve_cmd()
    if not cmd:
        return info
    try:
        _, out, _ = _run(["--version"])
        info["version"] = (out or "").strip().splitlines()[-1] if out.strip() else ""
        info["installed"] = True
    except Exception as e:
        info["error"] = str(e)[:160]
        return info
    try:
        d = cli_json("auth", "status")
        info["authenticated"] = bool(d.get("authenticated"))
        ak = (d.get("api_key") or {}).get("masked", "")
        info["api_key_masked"] = ak
        info["console_masked"] = (d.get("console") or {}).get("masked", "")
    except Exception as e:
        info["error"] = str(e)[:160]
    return info


def login() -> dict:
    """拉起 `bl auth login --console`（浏览器授权），独立进程，不阻塞 UI。"""
    base = _resolve_cmd()
    if not base:
        return {"started": False, "message": "没找到 bl 命令，先 npm i -g bailian-cli"}
    cmd = base + ["auth", "login", "--console"]
    if sys.platform == "win32" and base[0].lower().endswith((".cmd", ".bat")):
        cmd = ["cmd", "/c"] + cmd
    log_path = os.path.join(os.environ.get("TEMP", "."), "bailian-cli-login.log")
    try:
        log = open(log_path, "w", encoding="utf-8", buffering=1)
        flags = (0x00000008 | _CREATE_NO_WINDOW) if sys.platform == "win32" else 0
        subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         creationflags=flags, close_fds=True)
        return {"started": True, "message": "浏览器已打开，完成阿里云授权后自动生效", "log": log_path}
    except Exception as e:
        return {"started": False, "message": f"{type(e).__name__}: {e}"}


# ---------------------------------------------------------------- 数据拉取
def _pct(v) -> float | None:
    """bl 里比例是 0~1 的小数，也可能是百分数，统一成已用百分比。"""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    if 0.0 <= f <= 1.0:
        f *= 100.0
    return max(0.0, min(100.0, f))


def fetch(cfg: dict) -> ProviderResult:
    if not _resolve_cmd():
        return need_config(ID, NAME, "没找到 bl 命令：先 npm i -g bailian-cli，再在设置里登录")

    r = ProviderResult(id=ID, name=NAME, configured=True)
    try:
        try:
            plan = cli_json("usage", "token-plan")
        except Exception as e:
            # console 会话过期时 bl 返回一段原始 JSON，直接摆到卡片上没法操作。
            # 单独认出来，降成「需要配置」，卡片上就会出现「去设置」。
            if "Console session is not logged in or has expired" in str(e):
                return need_config(
                    ID, NAME, "百炼 CLI 的登录已过期，点设置里的「重新登录」授权一次即可")
            if not status().get("authenticated"):
                return need_config(ID, NAME, "点设置里的「登录百炼 CLI」，用阿里云账号授权后可读用量")
            raise
        has_plan = bool(plan.get("hasQuotaData"))
        used = _pct(plan.get("per1MonthPercentage"))
        reset_ms = plan.get("per1MonthResetTime")
        if has_plan and used is not None:
            r.windows.append(win("本月套餐额度", used,
                                 (reset_ms / 1000.0) if reset_ms else None))
            r.plan = "Token Plan"
        else:
            r.plan = "按量付费"

        free_models: list[dict] = []
        try:
            summary = cli_json("usage", "summary")
            free_models = summary.get("freeTier") or []
        except Exception as e:
            r.note = f"套餐已取到，免费额度接口未通：{e}"

        if free_models:
            used_ones = [m for m in free_models if (m.get("remainingPercent") or 0) < 100]
            r.metrics.append(metric("免费额度模型", f"{len(free_models)} 个"))
            r.metrics.append(metric("其中已动用", f"{len(used_ones)} 个"))
            for m in sorted(used_ones, key=lambda x: x.get("remainingPercent") or 0)[:3]:
                exp = m.get("expires")
                r.metrics.append(metric(
                    f"　{m.get('model')}",
                    f"剩 {m.get('remainingPercent')}%"
                    + (f" · {exp} 到期" if exp and exp != "2099-01-01" else "")))

        r.note = (r.note + " " if r.note else "") + "数据来自官方 bl CLI（bl usage），无需 AccessKey"
        r.ok = bool(r.windows or free_models)
        if not r.ok and not r.error:
            r.error = "CLI 已登录，但没有返回任何用量数据"
    except Exception as e:
        r.error = f"{type(e).__name__}: {e}"[:300]
    r.fetched_at = time.time()
    return r