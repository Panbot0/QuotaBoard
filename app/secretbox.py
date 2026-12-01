"""本地密钥库：Windows DPAPI（当前用户）加密后落盘。

- 文件：data/secrets.bin（格式 QBX1 + CryptProtectData 密文）
- 只有本机、本用户能解开；拷走文件或换账号都解不开
- 界面只拿掩码，明文不出进程
"""
from __future__ import annotations

import ctypes
import json
import os
import pathlib
import threading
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


def mask(value: str) -> str:
    """掩码：够长就留头 4 尾 4，短的只留尾 2。"""
    v = (value or "").strip()
    if not v:
        return ""
    if len(v) >= 14:
        return f"{v[:4]}…{v[-4:]}"
    if len(v) >= 8:
        return f"{v[:2]}…{v[-2:]}"
    return "…" + v[-2:]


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
            return {}
        try:
            return json.loads(unprotect(raw[len(MAGIC):]).decode("utf-8"))
        except Exception:
            # 换用户/换机器解不开：当成空库，不覆盖原文件
            return {}

    def _write(self, d: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        blob = MAGIC + protect(json.dumps(d, ensure_ascii=False).encode("utf-8"))
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(blob)
        try:
            os.chmod(tmp, 0o600)
        except Exception:
            pass
        os.replace(tmp, self.path)

    def _data(self) -> dict:
        if self._cache is None:
            self._cache = self._read()
        return self._cache

    # ---------- 对外 ----------
    def get(self, name: str) -> str:
        with self._lock:
            return self._data().get(name, "")

    def has(self, name: str) -> bool:
        return bool(self.get(name))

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

    def masked(self, name: str) -> str:
        return mask(self.get(name))

    def names(self) -> list[str]:
        return sorted(self._data().keys())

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