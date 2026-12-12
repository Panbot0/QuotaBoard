"""配置与密钥。

密钥：DPAPI 加密存在 data/secrets.bin（见 secretbox.py）。
数据目录：开发时是项目下 data/；打包成 exe 后是 exe 同级的 data/（可整目录拷走）。
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import pathlib
import sys
import threading

from .secretbox import SecretBox, atomic_bytes, protect, seal, unprotect
from .privacy import restrict

SERVICE = "QuotaBoard"                      # 旧版 keyring 服务名，仅用于迁移
KNOWN_SECRETS = ("deepseek_api_key", "volc_ak", "volc_sk")


def _app_root() -> pathlib.Path:
    if getattr(sys, "frozen", False):        # PyInstaller：exe 所在目录
        return pathlib.Path(sys.executable).resolve().parent
    module_root = pathlib.Path(__file__).resolve().parent
    project_root = module_root.parent
    # 源码集中在 source/ 下，但开发数据仍放在项目根目录 data/。
    return project_root.parent if project_root.name == "source" else project_root


ROOT = _app_root()
INSTALL_ID = hashlib.sha256(os.fsencode(os.path.normcase(ROOT))).hexdigest()[:12]


def _pick_data_dir() -> pathlib.Path:
    """优先 exe 旁的 data/（便携），不可写时退回 %LOCALAPPDATA%\\QuotaBoard。"""
    cands = [ROOT / "data"]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        cands.append(pathlib.Path(local) / "QuotaBoard" / INSTALL_ID)
    for cand in cands:
        try:
            cand.mkdir(parents=True, exist_ok=True)
            probe = cand / ".write-probe"
            probe.write_text("1", encoding="utf-8")
            probe.unlink()
            return cand
        except Exception:
            continue
    return ROOT / "data"


DATA = _pick_data_dir()


def secure_storage():
    restrict(DATA)
    if getattr(sys, "frozen", False):
        try:
            restrict(pathlib.Path(sys.executable))
        except Exception:
            # Installed copies may be owned by an administrator.
            if os.access(sys.executable, os.W_OK) and ROOT == DATA.parent:
                raise
    if CONFIG_PATH.exists():
        with _lock:
            cfg = load()
            if cfg.get("accounts"):
                save(cfg)
    from .secretbox import seal_session
    profiles = DATA / "accounts"
    if profiles.is_dir() and profiles.resolve() == DATA.resolve() / "accounts":
        for profile in profiles.iterdir():
            if profile.is_dir() and profile.resolve() == profiles.resolve() / profile.name:
                for cli in (".grok", ".codex"):
                    try:
                        seal_session(profile / cli / "auth.json")
                    except (OSError, ValueError):
                        # Leave unreadable profiles intact so other accounts can still start.
                        continue
    for name in ("gemini_token.json", "app.log", "widget.log", "server.log", "gui.log", "window.log"):
        old = DATA / name
        archived = DATA / (name + ".dpapi")
        if old.is_file() and old.stat().st_size and not archived.exists():
            if old.lstat().st_file_attributes & 0x400 or old.stat().st_nlink != 1:
                continue
            raw = old.read_bytes()
            atomic_bytes(archived, seal(raw))
            if old.read_bytes() == raw:
                try:
                    old.unlink()
                except PermissionError:
                    pass


CONFIG_PATH = DATA / "config.json"
LEGACY_PLAINTEXT = DATA / "secrets.json"
BOX = SecretBox(DATA / "secrets.bin")

_lock = threading.RLock()
_migrated = False

ORDER_DEFAULT = ["codex", "grok", "gemini", "deepseek", "volc", "aliyun"]

DEFAULTS: dict = {
    "refresh": {"fast": 300, "slow": 300},
    "order": list(ORDER_DEFAULT),
    "autostart": False,
    "auto_update": True,
    "language": "zh",
    "enabled": {
        "codex": True, "grok": True, "gemini": True,
        "deepseek": True, "volc": True, "aliyun": True,
    },
    "volc": {"region": "cn-beijing"},
    "aliyun": {"region": "cn-hangzhou"},
    "widget": {"enabled": False, "y": None, "theme": "classic"},
}


def _migrate_once() -> None:
    """把旧版的 keyring / 明文 secrets.json 搬进加密库，搬完删旧副本。"""
    global _migrated
    if _migrated:
        return
    _migrated = True
    moved: dict[str, str] = {}
    try:
        if LEGACY_PLAINTEXT.exists():
            raw = json.loads(LEGACY_PLAINTEXT.read_text(encoding="utf-8"))
            moved.update({k: v for k, v in raw.items() if isinstance(v, str)})
    except Exception:
        pass
    try:
        import keyring
        for name in KNOWN_SECRETS:
            v = keyring.get_password(SERVICE, name)
            if v:
                moved[name] = v
    except Exception:
        pass
    if not moved:
        return
    try:
        BOX.import_from(moved)
    except Exception:
        return
    try:
        if LEGACY_PLAINTEXT.exists():
            LEGACY_PLAINTEXT.unlink()
    except Exception:
        pass
    try:
        import keyring
        for name in moved:
            try:
                keyring.delete_password(SERVICE, name)
            except Exception:
                pass
    except Exception:
        pass


# ---------------------------------------------------------------- 密钥
def get_secret(name: str, env: str | None = None) -> str:
    if env and os.environ.get(env):
        return os.environ[env]
    _migrate_once()
    return BOX.get(name)


# ---------------------------------------------------------------- 配置
def load() -> dict:
    cfg = json.loads(json.dumps(DEFAULTS))
    with _lock:
        existing = CONFIG_PATH.exists() or any(
            (DATA / name).exists() for name in ("history.db", "secrets.bin", "secrets.json")
        )
        try:
            raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {}
        if "private_names" in raw:
            names = json.loads(unprotect(base64.b64decode(raw.pop("private_names"), validate=True)))
            for row in raw.get("accounts", []):
                row.update(names.get(row["id"], {}))
        for k, v in raw.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
        if "accounts" not in cfg:
            cfg["accounts"] = [
                {"id": pid, "provider": pid, "name": "", "legacy": True,
                 "enabled": cfg["enabled"].get(pid, True)}
                for pid in ORDER_DEFAULT
            ] if existing else []
    return cfg


def save(cfg: dict) -> None:
    with _lock:
        public = dict(cfg)
        if cfg.get("accounts"):
            rows = [dict(row) for row in cfg["accounts"]]
            names = {row["id"]: {k: row.pop(k) for k in ("identity", "name") if k in row} for row in rows}
            public["accounts"] = rows
            public["private_names"] = base64.b64encode(protect(json.dumps(names).encode())).decode()
        atomic_bytes(CONFIG_PATH, json.dumps(public, ensure_ascii=False, indent=2).encode())


def update(change):
    """串行提交配置修改，避免后保存的一项覆盖同时更新的其他设置。"""
    with _lock:
        cfg = load()
        result = change(cfg)
        save(cfg)
        return result
