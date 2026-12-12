"""本地密钥库：Windows DPAPI（当前用户）加密后落盘。

- 文件：data/secrets.bin（格式 QBX1 + CryptProtectData 密文）
- 只有本机、本用户能解开；拷走文件或换账号都解不开
- 界面不读取密钥，明文不出进程
"""
from __future__ import annotations

import ctypes
import json
import os
import pathlib
import threading
import tempfile
from ctypes import wintypes

MAGIC = b"QBX1"
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _in_blob(data: bytes):
    buf = ctypes.create_string_buffer(data, len(data))
    return _BLOB(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def protect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    b_in, _keep = _in_blob(data)
    b_out = _BLOB()
    ok = crypt32.CryptProtectData(ctypes.byref(b_in), "QuotaBoard", None, None, None,
                                  CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(b_out))
    if not ok:
        raise OSError(f"CryptProtectData 失败：{ctypes.get_last_error()}")
    try:
        return ctypes.string_at(b_out.pbData, b_out.cbData)
    finally:
        kernel32.LocalFree(b_out.pbData)


def unprotect(data: bytes) -> bytes:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    b_in, _keep = _in_blob(data)
    b_out = _BLOB()
    ok = crypt32.CryptUnprotectData(ctypes.byref(b_in), None, None, None, None,
                                    CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(b_out))
    if not ok:
        raise OSError(f"CryptUnprotectData 失败：{ctypes.get_last_error()}")
    try:
        return ctypes.string_at(b_out.pbData, b_out.cbData)
    finally:
        kernel32.LocalFree(b_out.pbData)


def atomic_bytes(path, payload):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = pathlib.Path(tmp.name)
        try:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
        except Exception:
            tmp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        os.replace(name, path)
    finally:
        name.unlink(missing_ok=True)


def seal(payload):
    blob = MAGIC + protect(payload)
    if unprotect(blob[len(MAGIC):]) != payload:
        raise OSError("加密校验失败")
    return blob


def read_session(path):
    raw = path.read_bytes()
    if raw.startswith(MAGIC):
        raw = unprotect(raw[len(MAGIC):])
    return json.loads(raw.decode("utf-8-sig"))


def seal_session(path):
    if not path.is_file():
        return
    if (path.resolve() != path.parent.parent.resolve() / path.parent.name / path.name
            or path.stat().st_nlink != 1):
        raise OSError("Linked session file")
    raw = path.read_bytes()
    if raw.startswith(MAGIC):
        return
    if not isinstance(json.loads(raw.decode("utf-8-sig")), dict):
        raise ValueError("Invalid session")
    atomic_bytes(path, seal(raw))


class SecretBox:
    def __init__(self, path: pathlib.Path) -> None:
        self.path = pathlib.Path(path)
        self._lock = threading.RLock()
        self._cache: dict[str, str] | None = None

    # ---------- 磁盘 ----------
    def _read(self) -> dict:
        try:
            raw = self.path.read_bytes()
        except FileNotFoundError:
            return {}
        if not raw.startswith(MAGIC):
            raise OSError("密钥库格式异常，原文件已保留")
        try:
            data = json.loads(unprotect(raw[len(MAGIC):]))
            if not isinstance(data, dict) or not all(isinstance(v, str) for v in data.values()):
                raise ValueError()
            return data
        except Exception as exc:
            raise OSError("密钥库无法解密，原文件已保留") from exc

    def _write(self, d: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = seal(json.dumps(d, ensure_ascii=False).encode("utf-8"))
        if self.path.exists():
            if self._read() != self._cache:
                raise OSError("密钥库已变化，请重新启动")
            atomic_bytes(self.path.with_suffix(".bin.bak"), self.path.read_bytes())
        atomic_bytes(self.path, blob)

    def _data(self) -> dict:
        if self._cache is None:
            self._cache = self._read()
        return self._cache

    # ---------- 对外 ----------
    def get(self, name: str) -> str:
        with self._lock:
            return self._data().get(name, "")

    def set(self, name: str, value: str) -> None:
        with self._lock:
            d = dict(self._data())
            value = (value or "").strip()
            if value:
                d[name] = value
            else:
                d.pop(name, None)
            self._write(d)
            self._cache = d

    def remove(self, names) -> None:
        with self._lock:
            original = self._data()
            retained = {key: value for key, value in original.items() if key not in names}
            if len(retained) != len(original):
                self._write(retained)
                self._cache = retained
                atomic_bytes(self.path.with_suffix(".bin.bak"), self.path.read_bytes())

    def import_from(self, other: dict[str, str]) -> None:
        """把旧存储（凭据管理器 / 明文文件）里的值迁进来。"""
        with self._lock:
            d = dict(self._data())
            changed = False
            for k, v in other.items():
                if v and not d.get(k):
                    d[k] = v
                    changed = True
            if changed:
                self._write(d)
                self._cache = d
