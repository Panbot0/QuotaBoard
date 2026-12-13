"""后台轮询：每个账号独立取数、缓存和退避。"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import accounts, config, i18n, store
from .providers import fetch_one, gemini


class Scheduler:
    def __init__(self) -> None:
        self.results: dict[str, dict] = {}
        self.due: dict[str, float] = {}
        self.fails: dict[str, int] = {}
        self.inflight: set[str] = set()
        self._retired_profiles = {}
        self.revisions: dict[str, int] = {}
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="quota")
        self.notify = None
        self._alerted: dict[str, float] = {}

    def start(self) -> None:
        if not config.CONFIG_PATH.exists():
            config.update(lambda cfg: None)
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def invalidate(self, aid: str) -> None:
        with self.lock:
            self.results.pop(aid, None)
            self.fails.pop(aid, None)
            self.due.pop(aid, None)
            self._alerted.pop(aid, None)
            self._alerted.pop(aid + accounts.CODING_SUFFIX, None)
            self.revisions[aid] = self.revisions.get(aid, 0) + 1

    def refresh(self, aid: str = "all", force: bool = True) -> list[str]:
        queued = []
        with self.lock:
            cfg = config.load()
            now = time.time()
            for row in accounts.ordered(cfg):
                key = row["id"]
                if (aid not in ("all", key) or not row.get("enabled", True)
                        or key in self.inflight or (not force and self.due.get(key, 0) > now)):
                    continue
                if row["provider"] == gemini.ID:
                    last = self.results.get(key)
                    if last and last["ok"] and now - last["fetched_at"] < gemini.CACHE_SECONDS:
                        continue
                revision = self.revisions.get(key, 0)
                self.inflight.add(key)
                self._pool.submit(self._run, row, cfg, revision)
                queued.append(key)
        return queued

    def state(self) -> dict:
        with self.lock:
            return {"results": dict(self.results), "inflight": sorted(self.inflight)}

    def retire_profiles(self, aid, paths) -> None:
        with self.lock:
            if aid in self.inflight:
                self._retired_profiles.setdefault(aid, set()).update(paths)
            else:
                for path in paths:
                    accounts.remove_managed_profile(path)

    def _run(self, row: dict, cfg: dict, revision: int) -> None:
        aid = row["id"]
        provider = row["provider"]
        try:
            res = fetch_one(provider, accounts.fetch_config(cfg, row)).as_dict()
        except Exception:
            res = {"ok": False, "configured": True, "name": provider,
                   "error": "无法读取此账号的本地凭据", "fetched_at": time.time()}
        res.update(id=aid, provider=provider)
        with self.lock:
            self.inflight.discard(aid)
            for path in self._retired_profiles.pop(aid, ()):
                accounts.remove_managed_profile(path)
            if self.revisions.get(aid, 0) != revision:
                return
            identity = res.get("account")
            if identity and identity != row.get("identity"):
                def remember(current):
                    for item in current["accounts"]:
                        if item["id"] == aid and accounts.profile_path(item) == accounts.profile_path(row):
                            item["identity"] = identity
                            res["account_name"] = accounts.display_name(item)
                            break
                try:
                    config.update(remember)
                except OSError:
                    pass
            res.setdefault("account_name", accounts.display_name(row) or identity or "")
            self.results[aid] = res
            failures = (min(self.fails.get(aid, 0) + 1, 8)
                        if not res.get("ok") and res.get("configured", True) else 0)
            self.fails[aid] = failures
            interval = cfg["refresh"]["fast"]
            self.due[aid] = time.time() + (min(interval * (2 ** failures), 1800) if failures else interval)
            if res.get("ok"):
                for card in accounts.card_results(aid, res).values():
                    try:
                        store.record(card, accounts.history_key(row, card["id"]))
                    except Exception:
                        pass
                    self._maybe_alert(card, cfg.get("language"))

    def _maybe_alert(self, res: dict, lang: str | None = None) -> None:
        if not self.notify:
            return
        hot = [w for w in (res.get("windows") or []) if (w.get("used") or 0) >= 90]
        if not hot:
            return
        now = time.time()
        if now - self._alerted.get(res["id"], 0) < 1800:
            return
        self._alerted[res["id"]] = now
        w = hot[0]
        name = i18n.tr_provider(res.get("provider", ""), res["name"], lang)
        label = i18n.tr_text(w["label"], lang)
        used = f"{w['used']:.0f}%"
        message = f"{name} · {label} · {used} used" if i18n.norm_lang(lang) == "en" else f"{name} {label} 已用 {used}"
        try:
            self.notify(message, name)
        except Exception:
            pass

    def _loop(self) -> None:
        last_prune = 0.0
        while not self._stop.is_set():
            try:
                self.refresh(force=False)
                now = time.time()
                if now - last_prune > 3600:
                    store.prune()
                    if not last_prune:
                        threading.Thread(target=store.migrate_history, daemon=True).start()
                    last_prune = now
            except Exception:
                pass
            self._stop.wait(1.0)


scheduler = Scheduler()
