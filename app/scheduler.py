"""后台轮询：每个数据源独立节奏、独立退避，互不阻塞。"""
from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import config, store
from .providers import BY_ID, PROVIDERS, fetch_one, gemini


class Scheduler:
    def __init__(self) -> None:
        self.results: dict[str, dict] = {}
        self.due: dict[str, float] = {p.ID: 0.0 for p in PROVIDERS}
        self.fails: dict[str, int] = {p.ID: 0 for p in PROVIDERS}
        self.inflight: set[str] = set()
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pool = ThreadPoolExecutor(max_workers=6, thread_name_prefix="quota")
        self.last_tick = time.time()
        self.notify = None          # main 里接上托盘通知
        self._alerted: dict[str, float] = {}

    # ---------- 对外 ----------
    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._pool.shutdown(wait=False, cancel_futures=True)

    def refresh(self, pid: str = "all", force: bool = True) -> list[str]:
        cfg = config.load()
        targets = [p.ID for p in PROVIDERS if pid in ("all", p.ID)] if pid != "all" else list(BY_ID)
        if pid != "all":
            targets = [pid] if pid in BY_ID else []
        queued = []
        for t in targets:
            if not cfg["enabled"].get(t, True):
                continue
            with self.lock:
                if t in self.inflight:
                    continue
                if t == gemini.ID:
                    last = self.results.get(t)
                    if last and last["ok"] and time.time() - last["fetched_at"] < gemini.CACHE_SECONDS:
                        continue
                self.inflight.add(t)
                if force:
                    self.due[t] = time.time()
            self._pool.submit(self._run, t, cfg)
            queued.append(t)
        return queued

    def state(self) -> dict:
        with self.lock:
            return {
                "results": {k: v for k, v in self.results.items()},
                "inflight": sorted(self.inflight),
                "now": time.time(),
            }

    # ---------- 内部 ----------
    def _run(self, pid: str, cfg: dict) -> None:
        t0 = time.time()
        res = fetch_one(pid, cfg).as_dict()
        with self.lock:
            self.results[pid] = res
            self.inflight.discard(pid)
            ok = bool(res.get("ok")) or (not res.get("configured", True))
            if res.get("ok"):
                self.fails[pid] = 0
                interval = cfg["refresh"]["fast"]
            elif not res.get("configured", True):
                self.fails[pid] = 0
                interval = cfg["refresh"]["fast"]
            else:
                self.fails[pid] += 1
                base = cfg["refresh"]["fast"]
                interval = min(base * (2 ** self.fails[pid]), 1800)
            self.due[pid] = time.time() + interval
        if res.get("ok"):
            try:
                store.record(res)
            except Exception:
                pass
            self._maybe_alert(res)
        _ = t0

    def _maybe_alert(self, res: dict) -> None:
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
        try:
            self.notify(f"{res['name']} {w['label']} 已用 {w['used']:.0f}%", res["name"])
        except Exception:
            pass

    def _loop(self) -> None:
        last_prune = 0.0
        time.sleep(0.3)
        self.refresh("all")
        while not self._stop.is_set():
            try:
                cfg = config.load()
                now = time.time()
                self.last_tick = now
                for p in PROVIDERS:
                    if not cfg["enabled"].get(p.ID, True) or p.ID in self.inflight:
                        continue
                    if self.due.get(p.ID, 0) <= now:
                        self.refresh(p.ID)
                if now - last_prune > 3600:
                    store.prune()
                    last_prune = now
            except Exception:
                pass
            self._stop.wait(1.0)


scheduler = Scheduler()