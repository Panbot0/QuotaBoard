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
from .privacy import cli_env, restrict

KEY_FIELDS = {"deepseek": ("deepseek_api_key",), "volc": ("volc_ak", "volc_sk")}
LOGIN_PROVIDERS = {"codex", "grok", "gemini", "aliyun"}
CODING_SUFFIX = ":coding-plan"

def secure_profile(profile: Path | None) -> None:
    if profile is None:
        return
    profile.mkdir(parents=True, exist_ok=True)
    restrict(profile)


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
    key = row.get("profile_id") or (None if row.get("legacy") else row["id"])
    if not key:
        return None
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", key):
        raise OSError("Invalid account profile")
    path = config.DATA / "accounts" / key
    if path.resolve() != config.DATA.resolve() / "accounts" / key:
        raise OSError("Linked account profile")
    return path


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
        logging.getLogger(__name__).warning("Could not remove retired account profile")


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


def profile_env(profile: Path | None) -> dict:
    env = cli_env()
    if profile is None:
        return env
    env.pop("HOMEDRIVE", None)
    env.pop("HOMEPATH", None)
    home = str(profile)
    env.update(HOME=home, USERPROFILE=home, CODEX_HOME=str(profile / ".codex"),
               GROK_HOME=str(profile / ".grok"), AGY_CLI_FORCE_FILE_TOKEN_STORAGE="1")
    return env


def spawn_login(args: list[str], profile: Path | None, env: dict | None = None):
    if profile is not None:
        profile.mkdir(parents=True, exist_ok=True)
    return subprocess.Popen(args, cwd=profile or Path.home(), env=env or cli_env(), close_fds=True,
                            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
