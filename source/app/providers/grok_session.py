"""Grok CLI 会话：只在本机 auth.json 上续期，协议跟官方 CLI 一致。

依据 xai-org/grok-build 的 xai-grok-login（Apache-2.0）：

- auth.json 是「签发方::client_id → 凭据」。访问令牌在 key，刷新令牌在 refresh_token。
- 过期或计费接口 401/403 时，向该签发方发现文档里的 token_endpoint
  提交 grant_type=refresh_token。client_id 用文件里的，不写死。
  有 principal_type / principal_id 时一并带上（团队登录）。
- 响应里的 refresh_token 会换掉旧的；没有这一项就保留原来的。
- 整个文件在独占锁里原子写回。锁是同目录的 auth.json.lock，用 flock
  （Windows 上是与 fs2 重叠的 LockFileEx），不删除锁文件。
- 拿到锁之后先重读。别的进程已经轮换过，就采用新的访问令牌，不再把旧的刷新令牌交出去。
- 锁超时就放弃这次续期。刷新令牌是一次性的，抢着提交会把 CLI 会话一起废掉。
- invalid_grant / invalid_client 不再重试，也不改文件。
- 这里的异常和日志不包含令牌。
"""
from __future__ import annotations

import datetime as dt
import json
import os
import sys
import threading
import time
from pathlib import Path

import requests
from ..secretbox import MAGIC, read_session, seal

ISSUERS = ("https://auth.x.ai", "https://accounts.x.ai")

# 绑住导入时的函数。看板里别的请求被替换时，续期仍然打到签发方。
_http_get = requests.get
_http_post = requests.post

EARLY_DEFAULT = 300
FALLBACK_TTL = 30 * 24 * 3600
LOCK_TIMEOUT = 25.0
DISCOVERY_TTL = 3600.0
LEGACY_SCOPE = "https://accounts.x.ai/sign-in"
API_KEY_SCOPE = "xai::api_key"

_proc_lock = threading.Lock()
_discovery_cache: dict[str, tuple[str, float]] = {}


class RenewError(Exception):
    def __init__(self, message: str, *, relogin: bool = False, missing: bool = False):
        super().__init__(message)
        self.relogin = relogin
        self.missing = missing


def auth_path() -> Path:
    home = os.environ.get("GROK_HOME")
    base = Path(home) if home else Path.home() / ".grok"
    return base / "auth.json"


def early_secs() -> float:
    raw = os.environ.get("GROK_AUTH_EARLY_INVALIDATION_SECS")
    if raw is None or raw.strip() == "":
        return float(EARLY_DEFAULT)
    try:
        return max(0.0, float(raw))
    except ValueError:
        return float(EARLY_DEFAULT)


def _epoch(iso) -> float | None:
    if not isinstance(iso, str) or not iso:
        return None
    try:
        return dt.datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return None


def _rfc3339(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def access_stale(entry: dict, now: float, early: float) -> bool:
    exp = _epoch(entry.get("expires_at"))
    if exp is None:
        created = _epoch(entry.get("create_time"))
        if created is None:
            return False
        exp = created + FALLBACK_TTL
    return now >= (exp - early)


def _issuer_client(scope: str, entry: dict) -> tuple[str, str]:
    issuer = entry.get("oidc_issuer") if isinstance(entry.get("oidc_issuer"), str) else ""
    client = entry.get("oidc_client_id") if isinstance(entry.get("oidc_client_id"), str) else ""
    if "::" in scope:
        left, right = scope.split("::", 1)
        issuer = issuer or left
        client = client or right
    return issuer.rstrip("/"), client


def _can_refresh(entry: dict, issuer: str, client: str) -> bool:
    mode = str(entry.get("auth_mode") or "").lower()
    if mode in ("external", "api_key", "web_login"):
        return False
    if mode not in ("", "oidc"):
        return False
    refresh = entry.get("refresh_token")
    return isinstance(refresh, str) and bool(refresh) and bool(issuer) and bool(client)


def _rank(scope: str, entry: dict):
    mode = str(entry.get("auth_mode") or "").lower()
    if scope == LEGACY_SCOPE or mode == "web_login":
        return None
    key = entry.get("key")
    if not isinstance(key, str) or not key:
        return None
    issuer, _client = _issuer_client(scope, entry)
    if mode == "api_key" or scope == API_KEY_SCOPE:
        score = 1
    else:
        score = 10
        if mode == "oidc" or (
            mode != "external"
            and isinstance(entry.get("refresh_token"), str)
            and entry.get("refresh_token")
        ):
            score += 100
        if "auth.x.ai" in issuer or scope.startswith("https://auth.x.ai"):
            score += 20
    created = _epoch(entry.get("create_time")) or 0
    return (score, created)


def read_choice(path: Path | None = None) -> tuple[dict, str, dict | None]:
    path = path or auth_path()
    if not path.is_file():
        raise RenewError("还没有 Grok 会话，请打开「编辑配置」登录", relogin=True, missing=True)
    try:
        data = read_session(path)
    except Exception:
        raise RenewError("读取 Grok 登录文件失败，请在「编辑配置」中重新登录。", relogin=True) from None
    if not isinstance(data, dict):
        raise RenewError("Grok 登录文件无法识别，请在「编辑配置」中重新登录。", relogin=True)
    scopes = {"session": data} if isinstance(data.get("key"), str) else data
    best_scope = ""
    best_entry = None
    best_rank = None
    for scope, entry in scopes.items():
        if not isinstance(entry, dict):
            continue
        rank = _rank(str(scope), entry)
        if rank is None:
            continue
        if best_rank is None or rank > best_rank:
            best_scope = str(scope)
            best_entry = entry
            best_rank = rank
    return scopes, best_scope, best_entry


def _oauth_error(resp: requests.Response) -> str | None:
    try:
        body = resp.json()
    except Exception:
        return None
    err = body.get("error") if isinstance(body, dict) else None
    return err if isinstance(err, str) else None


def _token_endpoint(issuer: str) -> str:
    key = issuer.rstrip("/")
    if key not in ISSUERS:
        raise RenewError("不受信任的登录签发方，请重新登录。", relogin=True)
    cached = _discovery_cache.get(key)
    if cached and time.time() - cached[1] < DISCOVERY_TTL:
        return cached[0]
    try:
        resp = _http_get(
            key + "/.well-known/openid-configuration", allow_redirects=False,
            timeout=15,
            headers={"Accept": "application/json"},
        )
        resp.raise_for_status()
        doc = resp.json()
    except Exception:
        raise RenewError(
            "登录令牌需要续期，但暂时连不上签发方。请稍后再点「刷新」，或在「编辑配置」中重新登录。",
            relogin=True,
        ) from None
    endpoint = doc.get("token_endpoint") if isinstance(doc, dict) else None
    if (resp.status_code != 200 or doc.get("issuer", key) != key
            or not isinstance(endpoint, str) or not endpoint.startswith(key + "/")):
        raise RenewError("令牌地址与签发方不匹配，已停止续期。", relogin=True)
    _discovery_cache[key] = (endpoint, time.time())
    return endpoint


def _exchange(entry: dict, issuer: str, client: str) -> dict:
    data = {
        "grant_type": "refresh_token",
        "refresh_token": entry.get("refresh_token") or "",
        "client_id": client,
    }
    principal_type = entry.get("principal_type")
    principal_id = entry.get("principal_id")
    if isinstance(principal_type, str) and principal_type:
        data["principal_type"] = principal_type
    if isinstance(principal_id, str) and principal_id:
        data["principal_id"] = principal_id
    try:
        resp = _http_post(
            _token_endpoint(issuer), allow_redirects=False,
            data=data,
            timeout=15,
            headers={"Accept": "application/json"},
        )
    except requests.RequestException:
        raise RenewError(
            "登录令牌需要续期，但暂时连不上签发方。请稍后再点「刷新」，或在「编辑配置」中重新登录。",
            relogin=True,
        ) from None
    if resp.status_code != 200:
        if _oauth_error(resp) in ("invalid_grant", "invalid_client"):
            raise RenewError(
                "登录已失效，自动续期被拒绝。请在「编辑配置」中重新登录，并在浏览器完成授权。",
                relogin=True,
            )
        raise RenewError(
            "登录令牌续期没有成功。请稍后再点「刷新」，或在「编辑配置」中重新登录。",
            relogin=True,
        )
    try:
        body = resp.json()
    except Exception:
        body = None
    access = body.get("access_token") if isinstance(body, dict) else None
    if not isinstance(access, str) or not access:
        raise RenewError(
            "登录令牌续期没有成功。请稍后再点「刷新」，或在「编辑配置」中重新登录。",
            relogin=True,
        )
    return body


def _apply(store: dict, scope: str, entry: dict, body: dict, issuer: str, client: str, now: float, path: Path) -> str:
    updated = dict(entry)
    updated["key"] = body["access_token"]
    rotated = body.get("refresh_token")
    if isinstance(rotated, str) and rotated:
        updated["refresh_token"] = rotated
    updated["create_time"] = _rfc3339(now)
    expires_in = body.get("expires_in")
    if isinstance(expires_in, (int, float)) and not isinstance(expires_in, bool):
        updated["expires_at"] = _rfc3339(now + float(expires_in))
    else:
        updated.pop("expires_at", None)
    if not updated.get("auth_mode"):
        updated["auth_mode"] = "oidc"
    updated["oidc_issuer"] = issuer
    updated["oidc_client_id"] = client
    store[scope] = updated
    _atomic_write(path, store)
    return updated["key"]


def _atomic_write(path: Path, store: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(store, ensure_ascii=False, indent=2) + "\n"
    tmp = path.with_name(path.name + ".tmp")
    if path.exists() and path.read_bytes().startswith(MAGIC):
        tmp.write_bytes(seal(payload.encode("utf-8")))
    else:
        tmp.write_text(payload, encoding="utf-8")
    if os.name != "nt":
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    if os.name != "nt":
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass


def _lock_exclusive(fh) -> None:
    if sys.platform == "win32":
        import msvcrt
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            if getattr(exc, "winerror", None) in (32, 33, 36) or exc.errno in (13, 16, 36):
                raise BlockingIOError from exc
            raise
        return
    import fcntl
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(fh) -> None:
    if sys.platform == "win32":
        import msvcrt
        fh.seek(0)
        try:
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
        return
    import fcntl
    fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


def _write_holder(fh) -> None:
    try:
        fh.seek(0)
        fh.write(f"{os.getpid()}:{int(time.time())}".encode())
        fh.truncate()
        fh.flush()
    except OSError:
        pass


class _AuthLock:
    def __init__(self, path: Path, timeout: float):
        self.path = path
        self.timeout = timeout
        self._fh = None

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fh = open(self.path, "a+b")
        deadline = time.monotonic() + self.timeout
        while True:
            try:
                _lock_exclusive(fh)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    fh.close()
                    raise TimeoutError("auth.json.lock")
                time.sleep(0.05)
        self._fh = fh
        _write_holder(fh)
        return fh

    def __exit__(self, exc_type, exc, tb):
        fh = self._fh
        self._fh = None
        if fh is None:
            return False
        try:
            _unlock(fh)
        finally:
            fh.close()
        return False


def _adopt_after_wait(rejected_key: str | None, now: float, path: Path) -> str | None:
    try:
        _store, _scope, entry = read_choice(path)
    except RenewError:
        return None
    if not entry:
        return None
    key = entry.get("key")
    if not isinstance(key, str) or not key:
        return None
    if rejected_key is not None and key != rejected_key:
        return key
    if rejected_key is None and not access_stale(entry, now, early_secs()):
        return key
    return None


def _needs_refresh(entry: dict, rejected_key: str | None, now: float) -> bool:
    key = entry.get("key") if isinstance(entry.get("key"), str) else ""
    if rejected_key is not None and key == rejected_key:
        return True
    return access_stale(entry, now, early_secs())


def ensure_access_token(*, rejected_key: str | None = None, now: float | None = None,
                        lock_timeout: float = LOCK_TIMEOUT, path: Path | None = None) -> str:
    """返回还能用的访问令牌。过期或被 401/403 拒绝时，在锁里续期一次。"""
    moment = time.time() if now is None else now
    path = path or auth_path()
    with _proc_lock:
        _store, _scope, entry = read_choice(path)
        if entry is None:
            raise RenewError(
                "Grok 登录文件里没有可用的会话。请在「编辑配置」中重新登录。",
                relogin=True,
            )
        if not _needs_refresh(entry, rejected_key, moment):
            return entry["key"]
        issuer, client = _issuer_client(_scope, entry)
        if not _can_refresh(entry, issuer, client):
            raise RenewError(
                "登录令牌已过期，而且这次会话不能自动续期。请在「编辑配置」中重新登录。",
                relogin=True,
            )
        try:
            with _AuthLock(path.with_name("auth.json.lock"), lock_timeout):
                store, scope, entry = read_choice(path)
                if entry is None:
                    raise RenewError(
                        "Grok 登录文件里没有可用的会话。请在「编辑配置」中重新登录。",
                        relogin=True,
                    )
                key = entry.get("key") if isinstance(entry.get("key"), str) else ""
                if rejected_key is not None and key and key != rejected_key:
                    return key
                if not _needs_refresh(entry, rejected_key, moment):
                    return key
                issuer, client = _issuer_client(scope, entry)
                if not _can_refresh(entry, issuer, client):
                    raise RenewError(
                        "登录令牌已过期，而且这次会话不能自动续期。请在「编辑配置」中重新登录。",
                        relogin=True,
                    )
                body = _exchange(entry, issuer, client)
                return _apply(store, scope, entry, body, issuer, client, moment, path)
        except TimeoutError:
            adopted = _adopt_after_wait(rejected_key, moment, path)
            if adopted:
                return adopted
            raise RenewError(
                "Grok 正在更新登录，这次没有重复续期，以免把会话弄失效。请稍后再点「刷新」，或在「编辑配置」中重新登录。",
                relogin=True,
            ) from None
