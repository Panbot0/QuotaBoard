"""本地 HTTP 服务。"""
from __future__ import annotations

import json
import logging
import re
import secrets
import subprocess
import threading
import time
from functools import lru_cache
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import accounts, config, i18n, store
from .providers import BY_ID, PROVIDERS
from .runtime import API_SESSION, ON_LANGUAGE_CHANGE, ON_WIDGET_CHANGE, QUIT
from .scheduler import scheduler
from .secretbox import seal_session
from .updater import updater

WEB = Path(__file__).resolve().parent / "web"
_LOGIN_LOCK = threading.Lock()
_LOGINS = {}

app = FastAPI(title="QuotaBoard", docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"], www_redirect=False)


@app.middleware("http")
async def local_writes(request: Request, call_next):
    private = request.url.path.startswith("/api/")
    if private and not secrets.compare_digest(
        request.headers.get("x-quotaboard-session", "").encode(), API_SESSION.encode()
    ):
        return Response(status_code=403)
    origin = request.headers.get("origin")
    if (request.method not in ("GET", "HEAD") and origin
            and origin != f"http://{request.headers.get('host')}"):
        return Response(status_code=403)
    response = await call_next(request)
    if private:
        response.headers["Cache-Control"] = "no-store"
    return response


class RefreshBody(BaseModel):
    id: str = "all"


class AccountBody(BaseModel):
    provider: str
    name: str = Field(default="", max_length=160)
    enabled: bool = True
    region: str = Field(default="", max_length=40)
    credentials: dict[str, str] = Field(default_factory=dict)


class OrderBody(BaseModel):
    order: list[str] = Field(default_factory=list)


class SettingsBody(BaseModel):
    autostart: bool | None = None
    refresh_seconds: int | None = Field(default=None, ge=60, le=3600)
    widget: bool | None = None
    widget_theme: Literal["classic", "porcelain", "flight"] | None = None
    language: str | None = None
    auto_update: bool | None = None


def _account(cfg: dict, aid: str) -> dict:
    for row in cfg["accounts"]:
        if row["id"] == aid:
            return row
    raise HTTPException(404, "找不到这个账号")


@app.on_event("startup")
def _startup() -> None:
    scheduler.start()


@lru_cache(maxsize=1)
def _dashboard_html() -> bytes:
    page = (WEB / "index.html").read_text(encoding="utf-8")
    messages = json.dumps(i18n.EXACT_EN, ensure_ascii=False).replace("<", "\\u003c")
    return page.replace("/* messages-en */ {}", messages, 1).encode("utf-8")


@app.get("/")
def index():
    return Response(_dashboard_html(), media_type="text/html", headers={"Cache-Control": "no-store"})


@app.get("/assets/providers/{provider}.png")
def provider_icon(provider: str):
    if provider not in BY_ID:
        raise HTTPException(404)
    return FileResponse(WEB.parent / "assets" / "providers" / f"{provider}.png", media_type="image/png",
                        headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/state")
def state():
    cfg = config.load()
    rows = accounts.ordered(cfg)
    st = scheduler.state()
    upd = updater.status()
    return {
        "results": st["results"],
        "cards": accounts.ordered_cards(cfg, st["results"]),
        "inflight": st["inflight"],
        "now": time.time(),
        "language": i18n.norm_lang(cfg.get("language")),
        "update": {
            "available": upd["available"],
            "latest": upd["latest"],
            "checking": upd["checking"],
            "stage": upd["stage"],
        },
        "providers": [{"id": p.ID, "name": p.NAME} for p in PROVIDERS],
        "accounts": [{k: v for k, v in row.items() if k not in ("profile_id", "history_id")} for row in rows],
    }


@app.post("/api/order")
def set_order(body: OrderBody):
    def change(cfg):
        rows = accounts.ordered(cfg)
        ids = [row["id"] for row in rows]
        allowed = set(ids) | {row["id"] + accounts.CODING_SUFFIX for row in rows if row["provider"] == "volc"}
        wanted = dict.fromkeys([*body.order, *cfg.get("order", []), *ids])
        cfg["order"] = [cid for cid in wanted if cid in allowed]
        return cfg["order"]
    return {"order": config.update(change)}


@app.post("/api/accounts")
def save_account(body: AccountBody, aid: str | None = None):
    name = body.name.strip()
    provider = body.provider
    if provider not in BY_ID:
        raise HTTPException(400, "请选择提供商")
    region = body.region.strip()
    if region and (provider != "volc" or not re.fullmatch(r"[a-z0-9-]+", region)):
        raise HTTPException(400, "请填写有效的火山引擎地域")
    fields = accounts.KEY_FIELDS.get(provider, ())
    if any(k not in fields or len(v) > 4096 for k, v in body.credentials.items()):
        raise HTTPException(400, "凭据字段无效")

    staged_secret = None
    previous_secret = None

    def change(cfg):
        nonlocal staged_secret, previous_secret
        row = _account(cfg, aid) if aid is not None else {
            "id": uuid4().hex, "provider": provider,
        }
        if row["provider"] != provider:
            raise HTTPException(400, "账号的提供商无法更改")
        values = {key: value.strip() for key, value in body.credentials.items() if value.strip()}
        refresh = aid is None or row.get("enabled", True) != body.enabled
        if fields and (aid is None or values):
            existing = accounts.credentials(row)
            merged = existing | values
            if not all(merged.get(key) for key in fields):
                raise HTTPException(400, "请填写该提供商需要的全部凭据")
            if merged != existing:
                if aid is not None:
                    previous_secret = accounts.credential_slot(row)
                    row["history_id"] = uuid4().hex
                staged_secret = accounts.credential_slot(row)
                config.BOX.set(staged_secret, json.dumps(merged, ensure_ascii=False))
                row.pop("identity", None)
                refresh = True
        row.update(name=name, enabled=body.enabled)
        if provider == "volc":
            previous_region = row.get("region") or cfg.get("volc", {}).get("region", "cn-beijing")
            row["region"] = region or previous_region
            refresh = refresh or row["region"] != previous_region
        if aid is None:
            cfg["accounts"].append(row)
            # 旧版顺序里只有提供商，用现在的实际账号顺序保存。
            cfg.setdefault("order", []).append(row["id"])
        return dict(row), refresh

    with scheduler.lock:
        try:
            row, refresh = config.update(change)
        except Exception:
            if staged_secret:
                _remove_account_secrets({staged_secret})
            raise
        if previous_secret:
            _remove_account_secrets({previous_secret})
        if refresh:
            scheduler.invalidate(row["id"])
    return row


@app.put("/api/accounts/{aid}")
def edit_account(aid: str, body: AccountBody):
    return save_account(body, aid)


@app.delete("/api/accounts/{aid}")
def delete_account(aid: str):
    def change(cfg):
        row = _account(cfg, aid)
        fields = accounts.KEY_FIELDS.get(row["provider"])
        cfg["accounts"].remove(row)
        cfg["order"] = [value for value in cfg["order"] if accounts.account_id(value) != aid]
        return ({aid, accounts.credential_slot(row), *(fields if row.get("legacy") else ())}
                if fields else set())
    with _LOGIN_LOCK, scheduler.lock:
        if _LOGINS.get(aid, (None, None))[0] is not None:
            raise HTTPException(409, "请先结束此账号的登录再移除卡片")
        secret_slots = config.update(change)
        _remove_account_secrets(secret_slots)
        scheduler.invalidate(aid)
        scheduler.retire_profiles(aid, accounts.managed_profiles(aid))
        _LOGINS.pop(aid, None)
    return {"ok": True}


def _remove_account_secrets(slots: set[str]) -> None:
    if slots:
        try:
            config.BOX.remove(slots)
        except OSError:
            logging.getLogger(__name__).warning("Could not remove retired account credentials")


@app.post("/api/accounts/{aid}/login")
def login_account(aid: str):
    with _LOGIN_LOCK:
        row = _account(config.load(), aid)
        provider = row["provider"]
        if provider not in accounts.LOGIN_PROVIDERS:
            raise HTTPException(400, "请在编辑配置中填写凭据")
        if aid in _LOGINS and _LOGINS[aid][0] is not None:
            return {"running": True}
        profile_id = f"{aid}-{uuid4().hex}"
        profile = config.DATA / "accounts" / profile_id
        try:
            accounts.secure_profile(profile)
            process = BY_ID[provider].start_login(profile)
        except (OSError, RuntimeError) as exc:
            accounts.remove_managed_profile(profile)
            raise HTTPException(400, str(exc)) from None
        _LOGINS[aid] = (process, None)
    threading.Thread(target=_finish_login, args=(aid, process, profile_id), daemon=True).start()
    return {"running": True}


def _finish_login(aid, process, profile_id):
    try:
        code = process.wait(timeout=600) if isinstance(process, subprocess.Popen) else process.wait()
    except subprocess.TimeoutExpired:
        try:
            process.kill()
            process.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            pass
        code = 1
    except Exception:
        code = 1
    with _LOGIN_LOCK:
        staged = config.DATA / "accounts" / profile_id if profile_id else None
        if _LOGINS.get(aid, (None, None))[0] is not process:
            if staged:
                accounts.remove_managed_profile(staged)
            return
        if code == 0:
            def change(cfg):
                row = _account(cfg, aid)
                if staged and row["provider"] in ("codex", "grok"):
                    seal_session(staged / ("." + row["provider"]) / "auth.json")
                old = accounts.profile_path(row)
                row.pop("identity", None)
                if profile_id:
                    row["profile_id"] = profile_id
                return old
            try:
                with scheduler.lock:
                    old = config.update(change)
                    scheduler.invalidate(aid)
                    if old and old != staged and staged:
                        scheduler.retire_profiles(aid, (old,))
            except (HTTPException, OSError, ValueError):
                code = 1
        if code != 0 and staged:
            accounts.remove_managed_profile(staged)
        _LOGINS[aid] = (None, code)


@app.delete("/api/accounts/{aid}/login")
def cancel_login(aid: str):
    row = _account(config.load(), aid)
    if row["provider"] != "grok":
        raise HTTPException(400, "此登录流程不支持取消")
    with _LOGIN_LOCK:
        process, _ = _LOGINS.get(aid, (None, None))
        if process is not None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass
            _LOGINS[aid] = (None, 1)
    return {"running": False}


@app.get("/api/accounts/{aid}/login")
def login_status(aid: str):
    _account(config.load(), aid)
    with _LOGIN_LOCK:
        process, code = _LOGINS.get(aid, (None, None))
    return {"running": process is not None, "exit_code": code}


@app.post("/api/refresh")
def refresh(body: RefreshBody):
    return {"queued": scheduler.refresh(body.id)}


@app.get("/api/history/{aid}")
def history(aid: str, hours: float = 72):
    account = _account(config.load(), accounts.account_id(aid))
    series: dict[str, list] = {}
    for row in store.history(accounts.history_key(account, aid), hours):
        for w in (row["data"].get("windows") or []):
            if w.get("used") is not None:
                series.setdefault(w["label"], []).append([row["ts"], w["used"]])
    return {"series": [{"label": k, "points": v} for k, v in series.items()]}


@app.get("/api/settings")
def settings():
    cfg = config.load()
    return {
        "refresh": cfg["refresh"],
        "widget": cfg["widget"],
        "autostart": cfg["autostart"],
        "auto_update": bool(cfg.get("auto_update", True)),
        "language": i18n.norm_lang(cfg.get("language")),
    }


@app.post("/api/settings")
def set_settings(body: SettingsBody):
    new_lang = None
    if body.language is not None:
        if body.language not in i18n.SUPPORTED_LANGS:
            raise HTTPException(400, "不支持的语言选项")
        new_lang = body.language

    def change(cfg):
        if body.autostart is not None:
            from .main import set_autostart
            set_autostart(body.autostart)
            cfg["autostart"] = body.autostart
        if body.widget is not None:
            cfg["widget"]["enabled"] = body.widget
        if body.widget_theme is not None:
            cfg["widget"]["theme"] = body.widget_theme
        if body.refresh_seconds is not None:
            cfg["refresh"] = {"fast": body.refresh_seconds, "slow": body.refresh_seconds}
        if body.auto_update is not None:
            cfg["auto_update"] = body.auto_update
        if new_lang is not None:
            cfg["language"] = new_lang
    config.update(change)
    if body.refresh_seconds is not None:
        with scheduler.lock:
            scheduler.due.clear()
    if body.widget is not None and callable(ON_WIDGET_CHANGE[0]):
        try:
            ON_WIDGET_CHANGE[0]()
        except Exception:
            pass
    if new_lang is not None and callable(ON_LANGUAGE_CHANGE[0]):
        try:
            ON_LANGUAGE_CHANGE[0](new_lang)
        except Exception:
            pass
    return settings()


@app.get("/api/update/status")
def update_status():
    return updater.status()


@app.post("/api/update/check")
def update_check():
    updater.check()
    return updater.status()


@app.post("/api/update/install")
def update_install():
    try:
        return updater.start_install()
    except RuntimeError as exc:
        raise HTTPException(400, str(exc)) from None


@app.post("/api/quit")
def quit_app():
    QUIT.set()
    return {"ok": True}


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)
