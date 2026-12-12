"""便携 zip 只放最终用户要的文件，不带源码。

zip 根目录只有：
- QuotaBoard.exe
- README.md
- CHANGELOG.md
- LICENSE

网页和图标已经打进 onefile exe。需要先在本机用 Python 3.11 执行
python -m PyInstaller QuotaBoard.spec。
"""
from __future__ import annotations

import pathlib
import os
import sys
import zipfile

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "source"))

from app.version import VERSION  # noqa: E402

DOCS = ("README.md", "CHANGELOG.md", "LICENSE")


def main() -> None:
    if os.environ.get("GITHUB_REF_TYPE") == "tag" and os.environ.get("GITHUB_REF_NAME") != f"v{VERSION}":
        raise SystemExit(f"发布标签必须与应用版本一致（v{VERSION}）")
    exe = ROOT / "dist" / "QuotaBoard.exe"
    if not exe.is_file():
        raise SystemExit(f"缺少 {exe}，先运行 python -m PyInstaller QuotaBoard.spec")
    missing = [name for name in DOCS if not (ROOT / name).is_file()]
    if missing:
        raise SystemExit("缺少 " + ", ".join(missing))
    out = ROOT / f"QuotaBoard-release-{VERSION}_windows_x64.zip"
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        zipped.write(exe, "QuotaBoard.exe")
        for name in DOCS:
            zipped.write(ROOT / name, name)
    print(out)


if __name__ == "__main__":
    main()
