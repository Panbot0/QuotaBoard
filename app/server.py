"""本地 HTTP 服务：给窗口 UI 和浏览器提供数据。"""
from __future__ import annotations

import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from . import config, oauth_google, store
from .providers import PROVIDERS
from .scheduler import scheduler

QUIT = threading.Event()
WEB = Path(__file__).resolve().parent / "web"

app = FastAPI(title="QuotaBoard", docs_url=None, redoc_url=None)

SECRET_FIELDS = {
    "deepseek_api_key": "DeepSeek API Key",
    "volc_ak": "火山 AccessKey ID",
    "volc_sk": "火山 SecretAccessKey",
}


class RefreshBody(BaseModel):
    id: str = "all"


class SecretBody(BaseModel):
    name: str
    value: str = ""


class ToggleBody(BaseModel):
    id: str
    enabled: bool


class OrderBody(BaseModel):
    order: list[str] = []


class WidgetBody(BaseModel):
    enabled: bool | None = None
    y: int | None = None


@app.on_event("startup")
def _startup() -> None:
    scheduler.start()


@app.get("/")
def index():
    return FileResponse(WEB / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/state")
def state():
    cfg = config.load()
    st = scheduler.state()
    return {
        "results": st["results"],
        "inflight": st["inflight"],
        "now": time.time(),
        "enabled": cfg["enabled"],
        "refresh": cfg["refresh"],
        "providers": [{"id": p.ID, "name": p.NAME} for p in PROVIDERS],
        "order": _order(cfg),
    }


def _order(cfg: dict) -> list[str]:
    ids = [p.ID for p in PROVIDERS]
    out = [x for x in (cfg.get("order") or []) if x in ids]
    return out + [x for x in ids if x not in out]


@app.post("/api/order")
def set_order(body: OrderBody):
    cfg = config.load()
    ids = [p.ID for p in PROVIDERS]
    seen: list[str] = []
    for pid in body.order:
        if pid in ids and pid not in seen:
            seen.append(pid)
    cfg["order"] = seen + [x for x in ids if x not in seen]
    config.save(cfg)
    return {"ok": True, "order": cfg["order"]}


@app.post("/api/refresh")
def refresh(body: RefreshBody):
    queued = scheduler.refresh(body.id)
    return {"queued": queued}


@app.get("/api/history/{pid}")
def history(pid: str, hours: float = 72):
    rows = store.history(pid, hours)
    series: dict[str, list] = {}
    for row in rows:
        for w in (row["data"].get("windows") or []):
            if w.get("used") is None:
                continue
            key = w["label"]
            series.setdefault(key, []).append([row["ts"], w["used"]])
    return {"series": [{"label": k, "points": v} for k, v in series.items()]}


@app.get("/api/settings")
def settings():
    cfg = config.load()
    return {
        "secrets": {k: config.masked_secret(k) for k in SECRET_FIELDS},
        "labels": SECRET_FIELDS,
        "enabled": cfg["enabled"],
        "refresh": cfg["refresh"],
        "widget": cfg.get("widget", {}),
        "storage": config.storage_hint(),
        "gemini": (bool(oauth_google.load_token()), oauth_google.status()),
        "bailian": _bailian_status(),
    }


def _bailian_status() -> dict:
    from .providers import aliyun as ay
    try:
        return ay.status()
    except Exception as e:
        return {"installed": False, "authenticated": False, "error": str(e)[:160]}


@app.post("/api/settings/secret")
def set_secret(body: SecretBody):
    if body.name not in SECRET_FIELDS:
        raise HTTPException(400, "unknown field")
    config.set_secret(body.name, body.value.strip())
    rid = "deepseek" if body.name.startswith("deepseek") else body.name.split("_")[0]
    scheduler.refresh({"volc": "volc", "aliyun": "aliyun", "deepseek": "deepseek"}.get(rid, rid))
    return {"ok": True, "has": bool(config.get_secret(body.name))}


@app.post("/api/toggle")
def toggle(body: ToggleBody):
    cfg = config.load()
    if body.id not in cfg["enabled"]:
        raise HTTPException(400, "unknown provider")
    cfg["enabled"][body.id] = body.enabled
    config.save(cfg)
    if body.enabled:
        scheduler.refresh(body.id)
    return {"ok": True, "enabled": cfg["enabled"]}


@app.post("/api/widget")
def set_widget(body: WidgetBody):
    cfg = config.load()
    w = cfg.setdefault("widget", {"enabled": False, "y": None})
    if body.enabled is not None:
        w["enabled"] = body.enabled
    if body.y is not None:
        w["y"] = body.y
    config.save(cfg)
    return {"ok": True, "widget": w}


@app.get("/api/bailian/status")
def bailian_status():
    return _bailian_status()


@app.get("/api/grok/status")
def grok_status():
    from .providers import grok
    return grok.status()


@app.post("/api/grok/login")
def grok_login():
    from .providers import grok
    return grok.login()


@app.post("/api/bailian/login")
def bailian_login():
    from .providers import aliyun as ay
    return ay.login()


@app.post("/api/bailian/refresh")
def bailian_refresh():
    scheduler.refresh("aliyun")
    return {"queued": True}


@app.post("/api/gemini/launch")
def gemini_launch():
    from .providers import gemini as g
    ok = g.launch_app()
    if ok:
        scheduler.refresh("gemini")
    return {"ok": ok}


@app.post("/api/gemini/login")
def gemini_login():
    return oauth_google.start_login()


@app.get("/api/gemini/login/status")
def gemini_login_status():
    st = oauth_google.status()
    if st.get("status") == "ok":
        scheduler.refresh("gemini")
    return st


@app.post("/api/quit")
def quit_app():
    QUIT.set()
    return {"ok": True}


@app.get("/favicon.ico")
def favicon():
    return Response(status_code=204)