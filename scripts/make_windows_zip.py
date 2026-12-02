"""把 PyInstaller 打出的 QuotaBoard.exe 和当前源码打成发布 zip。

布局与 1.0.0 的 QuotaBoard-release-1.0.0_windows_x64.zip 相同：
顶层目录 QuotaBoard/，其中有 QuotaBoard.exe 以及 git 跟踪的源码。
需要先在 Windows 上执行 python -m PyInstaller QuotaBoard.spec。
"""
from __future__ import annotations

import pathlib
import subprocess
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent.parent


def version() -> str:
    ns: dict = {}
    exec((ROOT / "app" / "version.py").read_text(encoding="utf-8"), ns)
    return str(ns["VERSION"])


def tracked_files() -> list[str]:
    out = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
    return [item for item in out.decode("utf-8").split("\0") if item]


def build_zip(exe: pathlib.Path | None = None) -> pathlib.Path:
    exe = exe or (ROOT / "dist" / "QuotaBoard.exe")
    if not exe.is_file():
        raise SystemExit(
            f"找不到 {exe}。请先在 Windows 上运行 python -m PyInstaller QuotaBoard.spec"
        )
    dest = ROOT / "dist" / f"QuotaBoard-release-{version()}_windows_x64.zip"
    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for rel in tracked_files():
            path = ROOT / rel
            if path.is_file():
                archive.write(path, f"QuotaBoard/{rel.replace(chr(92), '/')}")
        archive.write(exe, "QuotaBoard/QuotaBoard.exe")
    return dest


if __name__ == "__main__":
    print(build_zip())
