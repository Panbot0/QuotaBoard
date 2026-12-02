"""Windows 登录自启：在当前用户的「启动」文件夹写 QuotaBoard.vbs。

不写注册表 Run，也不建计划任务。登录时由 wscript 执行该脚本。
"""
from __future__ import annotations

import os
import pathlib
import sys


def autostart_path() -> pathlib.Path:
    appdata = os.environ.get("APPDATA") or str(pathlib.Path.home() / "AppData/Roaming")
    return pathlib.Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup/QuotaBoard.vbs"


def _vbs_quote(value: str) -> str:
    """VBScript 双引号字符串。字符串里的引号要写成两个。"""
    return '"' + value.replace('"', '""') + '"'


def _command_arg(arg: str) -> str:
    """给 CreateProcess 用的参数。--background 没有空格，路径始终加引号。"""
    if arg == "--background":
        return arg
    return '"' + arg.replace('"', '\\"') + '"'


def autostart_argv() -> list[str]:
    """打包后启动 exe；从源码运行则启动 pythonw 和仓库根目录的 main.py。"""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--background"]
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    script = pathlib.Path(__file__).resolve().parent.parent / "main.py"
    return [pyw, str(script), "--background"]


def render_autostart_vbs(argv: list[str]) -> str:
    """生成启动脚本。

    WScript.Shell.Run 的第一个参数是 VBScript 字符串。命令行里的引号要加倍，
    并且必须在 ", 0, False" 之前把这个字符串关上。1.0.0 少写了结束引号，
    wscript 编译失败，登录时不会启动程序。
    """
    command = " ".join(_command_arg(arg) for arg in argv)
    return (
        'Set s = CreateObject("WScript.Shell")\r\n'
        f's.Run {_vbs_quote(command)}, 0, False\r\n'
    )


def set_autostart(on: bool) -> None:
    p = autostart_path()
    if not on:
        p.unlink(missing_ok=True)
        return
    # --background：登录后只驻托盘和桌面挂件，不弹出看板窗口
    text = render_autostart_vbs(autostart_argv())
    try:
        # newline="" 才保留 \r\n。默认的通用换行会把读回的内容和原文对不上。
        if p.is_file() and p.read_text(encoding="utf-8", newline="") == text:
            return
    except Exception:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8", newline="")
