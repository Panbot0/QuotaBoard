"""用 Antigravity CLI 的一次性命令查询 Gemini 订阅额度。"""
from __future__ import annotations

import datetime as dt
import json
import os
import pathlib
import re
import subprocess
import tempfile
import time
from contextlib import contextmanager

from ..accounts import profile_env, secure_profile, spawn_login
from .base import ProviderResult, metric, need_config, win

ID = "gemini"
NAME = "Gemini"
CACHE_SECONDS = 60
_WINDOWS = {"5h": "5 小时", "weekly": "本周"}
_TOKEN_FILE = "antigravity-oauth-token"


def _find_cli() -> pathlib.Path | None:
    name = "agy.exe" if os.name == "nt" else "agy"
    directories = [pathlib.Path(entry.strip('"')) for entry in os.get_exec_path()]
    if local_appdata := os.environ.get("LOCALAPPDATA"):
        directories.append(pathlib.Path(local_appdata) / "agy/bin")
    directories.append(pathlib.Path.home() / ".local/bin")

    for directory in directories:
        if directory.is_absolute() and (directory / name).is_file():
            return directory / name

    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    appdata_path = pathlib.Path(appdata)
    if not appdata_path.is_absolute():
        return None
    root = appdata_path / "OpenBot/provider-runtimes/antigravity"
    resolved_root = appdata_path.resolve() / "OpenBot/provider-runtimes/antigravity"
    candidates = []
    for cli in root.glob("win32-*/[0-9]*/bin/antigravity.exe"):
        version = cli.parent.parent.name
        if re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) and cli.is_file():
            parts = tuple(map(int, version.split(".")))
            if parts >= (1, 5, 22) and cli.resolve() == resolved_root / cli.relative_to(root):
                candidates.append((parts, cli))
    return max(candidates)[1] if candidates else None


def start_login(profile: pathlib.Path | None):
    cli = _find_cli()
    if cli is None:
        raise RuntimeError("请先安装 Antigravity CLI 1.5.22 或更新版本")
    env = profile_env(profile)
    env["AGY_CLI_DISABLE_AUTO_UPDATE"] = "true"
    return spawn_login([str(cli), "--log-file", os.devnull, "login"], profile, env)


@contextmanager
def _query_home(cli: pathlib.Path, profile: pathlib.Path | None):
    if profile is not None:
        secure_profile(profile)
        yield profile
        return
    state = pathlib.Path.home() / ".gemini"
    token = state / "antigravity-acp" / _TOKEN_FILE
    if (cli.name != "antigravity.exe" or (state / "antigravity-cli" / _TOKEN_FILE).is_file()
            or not token.is_file() or token.is_symlink()):
        yield None
        return
    # Only the legacy local card may share OpenBot's login. Never copy it into an account.
    with tempfile.TemporaryDirectory(dir=state, prefix="quotaboard-agy-") as name:
        home = pathlib.Path(name)
        secure_profile(home)
        link = home / ".gemini/antigravity-cli" / _TOKEN_FILE
        link.parent.mkdir(parents=True)
        try:
            link.symlink_to(token)
        except OSError:
            os.link(token, link)
        yield home


def _query(cli: pathlib.Path, profile: pathlib.Path | None = None) -> subprocess.CompletedProcess:
    env = profile_env(profile)
    env.update(AGY_CLI_DISABLE_AUTO_UPDATE="true", SSH_CONNECTION="127.0.0.1 0 127.0.0.1 0")
    return subprocess.run(
        [str(cli), "--log-file", os.devnull, "usage", "--json"],
        cwd=profile or pathlib.Path.home(), env=env, stdin=subprocess.DEVNULL, capture_output=True,
        text=True, encoding="utf-8", errors="replace", timeout=25,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _reset_at(value: str | None) -> float | None:
    if not isinstance(value, str):
        return None
    try:
        reset = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    # 1970 年是 CLI 给出的占位值。
    return reset.timestamp() if reset.year >= 2000 and reset.tzinfo else None


def _buckets(output: str) -> dict[str, dict]:
    payload = json.loads(output)
    command = payload["command"]
    if (payload["status"] != "SUCCESS" or command["name"] != "usage"
            or payload.get("num_turns") or payload.get("conversation_id")):
        raise ValueError("unexpected usage response")
    families: dict[str, dict] = {}
    for group in command["data"]["groups"]:
        for bucket in group.get("buckets", []):
            window = bucket.get("window")
            identity = bucket.get("id")
            remaining = bucket.get("remaining_fraction")
            if (window not in _WINDOWS or not isinstance(identity, str)
                    or not identity.endswith(f"-{window}") or bucket.get("disabled")
                    or type(remaining) not in (int, float) or not 0 <= remaining <= 1):
                continue
            family = identity.removesuffix(f"-{window}")
            limits = families.setdefault(family, {})
            if window not in limits or remaining < limits[window]["remaining_fraction"]:
                limits[window] = bucket
    return families


def _username(home: pathlib.Path) -> str:
    path = home / ".gemini/antigravity-cli" / _TOKEN_FILE
    try:
        profile = json.loads(path.read_text(encoding="utf-8"))
        value = profile.get("id_token_email")
        return value if isinstance(value, str) else ""
    except (OSError, ValueError, AttributeError):
        return ""


def fetch(cfg: dict) -> ProviderResult:
    cli = _find_cli()
    if cli is None:
        return need_config(ID, NAME, "未找到 Antigravity CLI，请安装 1.5.22 或更新版本")

    result = ProviderResult(id=ID, name=NAME, plan="Antigravity")

    try:
        with _query_home(cli, cfg.get("profile")) as profile:
            result.account = _username(profile or pathlib.Path.home())
            completed = _query(cli, profile)
    except subprocess.TimeoutExpired:
        result.error = "Antigravity CLI 查询超时"
        return result
    except OSError:
        result.error = "无法启动 Antigravity CLI"
        return result

    if completed.returncode:
        details = (completed.stdout + "\n" + completed.stderr).casefold()
        if "authentication required" in details or "not logged in" in details:
            return need_config(ID, NAME, "请在「编辑配置」中用 Google 账号登录")
        if "unknown command" in details:
            return need_config(ID, NAME, "请将 Antigravity CLI 更新到 1.5.22 或更新版本")
        result.error = f"Antigravity CLI 查询失败（退出码 {completed.returncode}）"
        return result

    try:
        families = _buckets(completed.stdout)
    except (ValueError, KeyError, TypeError, AttributeError):
        result.error = "Antigravity CLI 没有返回有效的额度数据"
        return result

    for family, limits in sorted(families.items()):
        if family != "gemini" and not family.startswith("gemini-"):
            continue
        prefix = "" if family == "gemini" else family.replace("-", " ").title() + " "
        for window, label in _WINDOWS.items():
            if bucket := limits.get(window):
                remaining = bucket["remaining_fraction"] * 100
                result.windows.append(win(prefix + label, 100 - remaining,
                                          _reset_at(bucket.get("reset_time")), f"剩余 {remaining:.0f}%"))

    third_party = families.get("3p", {})
    parts = [f"{label} {third_party[window]['remaining_fraction'] * 100:.0f}%"
             for window, label in (("5h", "5h"), ("weekly", "本周")) if window in third_party]
    if parts:
        result.metrics.append(metric("Claude / GPT 模型", " · ".join(parts)))

    result.ok = bool(result.windows)
    if not result.ok:
        result.error = "Antigravity CLI 没有返回 Gemini 额度"
    result.fetched_at = time.time()
    return result
