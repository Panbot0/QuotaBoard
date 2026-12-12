"""SQLite 快照历史，用于画趋势和看「上次成功时间」。"""
from __future__ import annotations

import json
import sqlite3
import threading
import time

from . import config
from .secretbox import MAGIC, seal, unprotect

DB = config.DATA / "history.db"
_lock = threading.Lock()
_conn: sqlite3.Connection | None = None


def _db() -> sqlite3.Connection:
    global _conn
    if _conn is None:
        _conn = sqlite3.connect(DB, check_same_thread=False)
        _conn.execute("PRAGMA journal_mode=WAL")
        _conn.execute("""CREATE TABLE IF NOT EXISTS snapshots(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            provider TEXT NOT NULL, ts REAL NOT NULL, ok INTEGER NOT NULL, payload TEXT NOT NULL)""")
        _conn.execute("CREATE INDEX IF NOT EXISTS idx_snap ON snapshots(provider, ts)")
        _conn.execute("PRAGMA secure_delete=ON")
        _conn.commit()
    return _conn


def record(result_dict: dict, history_key: str) -> None:
    if not result_dict.get("windows") and not result_dict.get("balances"):
        return
    slim = {"windows": result_dict.get("windows"), "balances": result_dict.get("balances")}
    with _lock:
        db = _db()
        db.execute("INSERT INTO snapshots(provider, ts, ok, payload) VALUES(?,?,?,?)",
                   (history_key, result_dict.get("fetched_at") or time.time(),
                    1 if result_dict.get("ok") else 0, seal(json.dumps(slim, ensure_ascii=False).encode("utf-8"))))
        db.commit()


def history(provider: str, hours: float = 72) -> list[dict]:
    since = time.time() - hours * 3600
    with _lock:
        rows = _db().execute(
            "SELECT ts, ok, payload FROM snapshots WHERE provider=? AND ts>=? ORDER BY ts",
            (provider, since)).fetchall()
    result = []
    for ts, ok, payload in rows:
        if isinstance(payload, bytes) and payload.startswith(MAGIC):
            payload = unprotect(payload[len(MAGIC):])
        result.append({"ts": ts, "ok": ok, "data": json.loads(payload)})
    return result


def migrate_history():
    while True:
        with _lock:
            db = _db()
            rows = db.execute("SELECT id,payload FROM snapshots WHERE typeof(payload)='text' LIMIT 128").fetchall()
            if not rows:
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchall()
                return
        encrypted = [(seal(p.encode("utf-8")), i) for i, p in rows]
        with _lock, db:
            db.executemany("UPDATE snapshots SET payload=? WHERE id=?", encrypted)


def prune(days: float = 21) -> None:
    with _lock:
        db = _db()
        db.execute("DELETE FROM snapshots WHERE ts < ?", (time.time() - days * 86400,))
        db.commit()
