"""把源码和 dist/QuotaBoard.exe 打成与 1.0.0 相同布局的便携 zip。

zip 内是 QuotaBoard/ 目录：仓库文件，再加上 QuotaBoard.exe。
需要先在本机用 Python 3.11 执行 python -m PyInstaller QuotaBoard.spec。
"""
from __future__ import annotations

import pathlib
import shutil
import subprocess
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.version import VERSION  # noqa: E402


def main() -> None:
    exe = ROOT / "dist" / "QuotaBoard.exe"
    if not exe.is_file():
        raise SystemExit(f"缺少 {exe}，先运行 python -m PyInstaller QuotaBoard.spec")
    pack = ROOT / "pack"
    stage = pack / "QuotaBoard"
    shutil.rmtree(stage, ignore_errors=True)
    stage.mkdir(parents=True)
    archive = pack / "src.tar"
    subprocess.check_call(["git", "archive", "HEAD", "-o", str(archive)], cwd=ROOT)
    subprocess.check_call(["tar", "-xf", str(archive), "-C", str(stage)])
    shutil.copy2(exe, stage / "QuotaBoard.exe")
    out = ROOT / f"QuotaBoard-release-{VERSION}_windows_x64.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        for path in stage.rglob("*"):
            if path.is_file():
                zipped.write(path, path.relative_to(stage.parent).as_posix())
    print(out)


if __name__ == "__main__":
    main()
