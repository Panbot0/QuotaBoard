"""模型提供商账号与其本地凭据。"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess

from . import config

KEY_FIELDS = {"deepseek": ("deepseek_api_key",), "volc": ("volc_ak", "volc_sk")}
LOGIN_PROVIDERS = {"codex", "grok", "gemini", "aliyun"}
CODING_SUFFIX = ":coding-plan"

_SECURED_PROFILES: set[str] = set()
_WINDOWS_USER_SID: str | None = None


def secure_profile(profile: Path | None) -> None:
    """给 CLI 隔离配置目录设置百炼要求的私有 Windows ACL。"""
    global _WINDOWS_USER_SID
    if profile is None or os.name != "nt":
        return
    path = Path(profile)
    key = os.path.normcase(str(path.resolve()))
    if key in _SECURED_PROFILES:
        return
    path.mkdir(parents=True, exist_ok=True)
    if _WINDOWS_USER_SID is None:
        try:
            raw = subprocess.check_output(
                ["whoami", "/user", "/fo", "csv", "/nh"],
                text=True, stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise RuntimeError("无法识别当前 Windows 用户，不能保护百炼账号配置目录。") from exc
        match = re.search(r'"(S-\d-[^"]+)"', raw)
        if not match:
            raise RuntimeError("无法识别当前 Windows 用户 SID，不能保护百炼账号配置目录。")
        _WINDOWS_USER_SID = match.group(1)

    directory_principals = (
        f"*{_WINDOWS_USER_SID}:(OI)(CI)F",
        "*S-1-5-18:(OI)(CI)F",
        "*S-1-5-32-544:(OI)(CI)F",
    )
    file_principals = tuple(item.replace(":(OI)(CI)F", ":F") for item in directory_principals)

    def set_acl(target: Path, grants: tuple[str, ...]) -> None:
        try:
            completed = subprocess.run(
                ["icacls", str(target), "/inheritance:r", "/grant:r", *grants, "/C"],
                capture_output=True, text=True, encoding="utf-8", errors="replace",
                check=False, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as exc:
            raise RuntimeError("找不到 icacls，不能保护百炼账号配置目录。") from exc
        report = (completed.stdout or "") + (completed.stderr or "")
        if completed.returncode != 0 or re.search(r"Failed processing\s+[1-9]", report):
            raise RuntimeError("无法保护百炼账号配置目录，请确认当前用户有权限访问该目录。")

    set_acl(path, directory_principals)
    state = path / ".bailian"
    if state.is_dir():
        for current, directories, files in os.walk(state, topdown=True, followlinks=False):
            for name in directories:
                set_acl(Path(current) / name, directory_principals)
            for name in files:
                set_acl(Path(current) / name, file_principals)
    _SECURED_PROFILES.add(key)


def account_id(card_id: str) -> str:
    return card_id.removesuffix(CODING_SUFFIX)


def ordered(cfg: dict) -> list[dict]:
    rows = {row["id"]: row for row in cfg.get("accounts", [])}
    ids = dict.fromkeys([*(account_id(key) for key in cfg.get("order", [])), *rows])
    return [rows[aid] for aid in ids if aid in rows]


def card_results(aid: str, result: dict | None) -> dict[str, dict | None]:
    coding = result.get("coding_plan") if result else None
    if not coding:
        return {aid: result}
    cid = aid + CODING_SUFFIX
    primary = {k: v for k, v in result.items() if k != "coding_plan"}
    secondary = {**primary, **coding, "id": cid, "error": ""}
    if not primary.get("plan", "").startswith("Agent Plan"):
        if primary.get("note") and "暂未查到" in primary["note"]:
            secondary["note"] += " " + primary["note"]
        return {cid: secondary}
    secondary.update(balances=[], metrics=[])
    return {aid: primary, cid: secondary}


def ordered_cards(cfg: dict, results: dict) -> list[dict]:
    groups = {row["id"]: card_results(row["id"], results.get(row["id"])) for row in ordered(cfg)}
    saved = cfg.get("order", [])
    cards: dict[str, dict] = {}
    for marker in [*saved, *groups]:
        aid = account_id(marker)
        group = groups.get(aid, {})
        for cid, result in group.items():
            if cid == marker or cid not in saved:
                cards.setdefault(cid, {"id": cid, "account_id": aid, "result": result})
    return list(cards.values())


def custom_name(row: dict) -> str:
    name = row.get("name", "")
    return "" if row.get("legacy") and name == "本机账号" else name


def display_name(row: dict) -> str:
    return custom_name(row) or row.get("identity", "")


def profile_path(row: dict) -> Path | None:
    if row.get("profile_id"):
        return config.DATA / "accounts" / row["profile_id"]
    if not row.get("legacy"):
        return config.DATA / "accounts" / row["id"]
    return None


def history_key(row: dict, card_id: str) -> str:
    generation = row.get("history_id") or row.get("profile_id")
    return f"{card_id}@{generation}" if generation else card_id


def managed_profiles(aid: str):
    root = config.DATA / "accounts"
    if not root.is_dir():
        return
    pattern = re.compile(re.escape(aid) + r"-[a-f0-9]{32}")
    for path in root.iterdir():
        if pattern.fullmatch(path.name) or (path.name == aid and re.fullmatch(r"[a-f0-9]{32}", aid)):
            yield path


def remove_managed_profile(path: Path) -> None:
    root = config.DATA / "accounts"
    if path.parent != root or not re.fullmatch(r"(?:[a-f0-9]{32}(?:-[a-f0-9]{32})?|(?:codex|gemini|grok|aliyun)-[a-f0-9]{32})", path.name):
        return
    try:
        for directory in (root, path):
            info = directory.lstat()
            if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
                return
        shutil.rmtree(path)
    except FileNotFoundError:
        pass
    except OSError:
        logging.getLogger(__name__).warning("Could not remove retired account profile", exc_info=True)


def credential_slot(row: dict) -> str:
    return history_key(row, row["id"])


def credentials(row: dict) -> dict:
    fields = KEY_FIELDS.get(row["provider"], ())
    stored = config.BOX.get(credential_slot(row)) if fields else ""
    if stored:
        return json.loads(stored)
    if row.get("legacy"):
        envs = {"deepseek_api_key": "DEEPSEEK_API_KEY",
                "volc_ak": "VOLC_ACCESSKEY", "volc_sk": "VOLC_SECRETKEY"}
        return {key: config.get_secret(key, envs[key]) for key in fields}
    return {}


def fetch_config(cfg: dict, row: dict) -> dict:
    scoped = dict(cfg)
    provider = row["provider"]
    if profile := profile_path(row):
        scoped["profile"] = profile
    if provider in KEY_FIELDS:
        scoped["credentials"] = credentials(row)
    if provider == "volc" and row.get("region"):
        scoped["volc"] = {"region": row["region"]}
    return scoped


def profile_env(profile: Path) -> dict:
    # Go、Node 与各 CLI 在 Windows 上查找用户目录的顺序不同。
    excluded = ("HOMEDRIVE", "HOMEPATH", "XDG_", "BAILIAN_", "DASHSCOPE_",
                "ALIBABA_CLOUD_", "ANTIGRAVITY_", "AGY_", "GEMINI_", "GOOGLE_",
                "GCLOUD_", "CLOUDSDK_", "CODEX_", "GROK_", "OPENAI_API_KEY", "XAI_API_KEY")
    env = {k: v for k, v in os.environ.items()
           if not k.upper().startswith(excluded)}
    home = str(profile)
    env.update(HOME=home, USERPROFILE=home, CODEX_HOME=str(profile / ".codex"),
               GROK_HOME=str(profile / ".grok"), AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1")
    return env


def spawn_login(args: list[str], profile: Path | None, env: dict | None = None):
    if profile is not None:
        profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(args, cwd=profile or Path.home(), env=env, close_fds=True,
                            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
