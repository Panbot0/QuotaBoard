"""入口：本地服务 + 托盘 + 窗口。"""
from __future__ import annotations

import argparse
import os
import pathlib
import socket
import sys
import threading
import time
import webbrowser

import uvicorn

from . import config
from .version import VERSION

ROOT = pathlib.Path(__file__).resolve().parent
ICON_PATH = config.DATA / "window.ico"


def free_port(start: int = 8765) -> int:
    for p in range(start, start + 60):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", p))
                return p
            except OSError:
                continue
    raise RuntimeError("找不到可用端口")


def serve(port: int):
    """在后台线程启动 uvicorn，返回 Server（用来判断到底绑没绑上）。"""
    from . import server
    cfg = uvicorn.Config(server.app, host="127.0.0.1", port=port,
                         log_level="warning", access_log=False)
    srv = uvicorn.Server(cfg)
    threading.Thread(target=srv.run, daemon=True).start()
    return srv


def wait_ready(url: str, timeout: float = 8.0) -> bool:
    import urllib.request
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f"{url}/api/state", timeout=0.4) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


def _port_free(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def boot_server(preferred: int = 0) -> tuple[int, str] | None:
    """先找空端口再启动。被占用的端口不再干等超时。"""
    ports = [preferred] if preferred else list(range(8765, 8825))
    for p in ports:
        if not _port_free(p):
            continue
        url = f"http://127.0.0.1:{p}"
        srv = serve(p)
        if wait_ready(url, 8.0):
            return p, url
        try:
            srv.should_exit = True
        except Exception:
            pass
    return None


_MUTEX = [None]


def already_running() -> bool:
    """同一用户只跑一个实例（自启 + 手动双击不会出现两个挂件）。"""
    import ctypes
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        _MUTEX[0] = k.CreateMutexW(None, 0, "Local\QuotaBoardSingleton")
        return ctypes.get_last_error() == 183    # ERROR_ALREADY_EXISTS
    except Exception:
        return False


def dpi_scale() -> float:
    """Windows 显示缩放：pywebview 的宽高按物理像素算，得乘上缩放比。"""
    import ctypes
    try:
        f = ctypes.windll.shcore.GetScaleFactorForDevice(0) / 100.0
        if f >= 1.0:
            return f
    except Exception:
        pass
    try:
        return max(1.0, ctypes.windll.user32.GetDpiForSystem() / 96.0)
    except Exception:
        return 1.0


def make_icon(size: int = 64):
    """固定的 75% 绿色轮盘。托盘、窗口、exe 共用，不随用量变化。"""
    from PIL import Image, ImageDraw
    ss = 4
    canvas = size * ss
    im = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = canvas / 2
    rad = canvas * 0.40
    wid = max(ss, int(round(canvas * 0.14)))
    box = (c - rad, c - rad, c + rad, c + rad)
    d.ellipse(box, outline=(58, 64, 72, 255), width=wid)
    d.arc(box, start=-90, end=-90 + 270, fill=(99, 192, 140, 255), width=wid)
    return im.resize((size, size), Image.Resampling.LANCZOS)


def write_ico(path) -> None:
    """多尺寸 .ico，图形与托盘图标一致。"""
    from PIL import Image
    big = make_icon(256)
    big.save(path, format="ICO",
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])


def icon_file() -> pathlib.Path:
    """用现成的 ico，启动时不再重画。打包后的程序图标和这个文件是同一张。"""
    if getattr(sys, "frozen", False):
        bundled = pathlib.Path(getattr(sys, "_MEIPASS", "")) / "app" / "assets" / "quota.ico"
        if bundled.is_file():
            return bundled
    asset = ROOT / "assets" / "quota.ico"
    if asset.is_file():
        return asset
    ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
    write_ico(ICON_PATH)
    return ICON_PATH


def autostart_path() -> pathlib.Path:
    appdata = os.environ.get("APPDATA") or str(pathlib.Path.home() / "AppData/Roaming")
    return pathlib.Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup/QuotaBoard.vbs"


def autostart_command() -> str:
    """开机时交给 WScript.Shell.Run 的命令行。路径加引号，避免被空格拆开。"""
    # --background：开机只驻托盘和桌面挂件，不弹出看板窗口
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pyw = sys.executable.replace("python.exe", "pythonw.exe")
    script = ROOT.parent / "main.py"
    return f'"{pyw}" "{script}" --background'


def autostart_vbs() -> str:
    """启动文件夹里的脚本。命令行必须放进成对的 VBScript 字符串。

    少了最外层结束引号时，窗口样式会被吞进字符串，整份脚本是语法错误，
    登录时 Windows Script Host 不会启动程序。
    """
    literal = '"' + autostart_command().replace('"', '""') + '"'
    return (
        'Set s = CreateObject("WScript.Shell")\r\n'
        f's.Run {literal}, 0, False\r\n')


def set_autostart(on: bool) -> None:
    p = autostart_path()
    if not on:
        p.unlink(missing_ok=True)
        return
    text = autostart_vbs()
    try:
        # newline=""：按文件原文比较。默认 read_text 会把 \r\n 折成 \n，永远对不上。
        if p.is_file() and p.read_text(encoding="utf-8", newline="") == text:
            return
    except Exception:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    # newline=""：Windows 上不要把脚本里已经写好的 \r\n 再翻译成 \r\r\n。
    p.write_text(text, encoding="utf-8", newline="")


def run_tray(url: str, stop_all) -> None:
    import pystray

    def show(icon=None, item=None):
        win = _window[0]
        if win:
            try:
                win.show()
                win.restore()
                return
            except Exception:
                pass
        webbrowser.open(url)

    def refresh(icon=None, item=None):
        import requests
        try:
            requests.post(f"{url}/api/refresh", json={"id": "all"}, timeout=5)
        except Exception:
            pass

    def toggle_startup(icon, item):
        on = not item.checked
        set_autostart(on)
        cfg = config.load(); cfg["autostart"] = on; config.save(cfg)
        icon.update_menu()

    def quit_app(icon=None, item=None):
        # 在菜单回调里 icon.stop() 会等这个回调返回，退出就被拖住。
        os._exit(0)

    icon = pystray.Icon(
        "quota-board", make_icon(), "额度看板",
        menu=pystray.Menu(
            pystray.MenuItem("打开看板", show, default=True),
            pystray.MenuItem("立即刷新", refresh),
            pystray.MenuItem("开机自启", toggle_startup,
                             checked=lambda i: autostart_path().exists()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", quit_app),
        ))
    _tray[0] = icon

    try:
        from .scheduler import scheduler
        scheduler.notify = lambda text, title=None: icon.notify(text, title or "额度看板")
    except Exception:
        pass
    icon.run()


_window: list = [None]
_tray: list = [None]
_webview: dict = {}
_wv_ready = threading.Event()


def _load_webview() -> None:
    try:
        import webview
        _webview["mod"] = webview
    except Exception as exc:
        _webview["err"] = exc
    finally:
        _wv_ready.set()


def _start_widget() -> None:
    try:
        from .widget import DesktopWidget
        DesktopWidget().start()
    except Exception:
        pass


def _ensure_streams() -> None:
    """pythonw 下 sys.stdout/stderr 是 None，uvicorn 的日志写进去会直接崩。"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        f = open(config.DATA / "app.log", "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def main() -> None:
    _ensure_streams()
    ap = argparse.ArgumentParser()
    ap.add_argument("--headless", action="store_true", help="只跑服务，不开窗口和托盘")
    ap.add_argument("--background", action="store_true", help="只驻托盘，不打开看板窗口")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--autostart", choices=["on", "off"], help="写入/删除开机自启后退出")
    args = ap.parse_args()

    if args.autostart:
        on = args.autostart == "on"
        set_autostart(on)
        cfg = config.load(); cfg["autostart"] = on; config.save(cfg)
        print(f"autostart={'on' if on else 'off'} -> {autostart_path()}")
        return

    # 开着自启时，每次启动都把入口重指到当前 exe（换了存放位置也能自愈）
    try:
        if config.load().get("autostart"):
            set_autostart(True)
    except Exception:
        pass

    if not args.headless and already_running():
        return                                   # 已有实例：交给托盘里的那个

    # 服务起来的同时去加载窗口库，两边都重，叠在一起跑
    if not args.headless:
        threading.Thread(target=_load_webview, daemon=True).start()

    got = boot_server(args.port)
    if not got:
        print("8765-8824 全部被占用或绑定失败，没有启动服务", file=sys.stderr)
        sys.exit(1)
    port, url = got

    from .scheduler import scheduler
    if not args.headless:
        threading.Thread(target=_start_widget, daemon=True).start()

    def stop_all():
        try:
            scheduler.stop()
        except Exception:
            pass

    if args.headless:
        print(f"额度看板运行在 {url}  (Ctrl+C 退出)")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            stop_all()
        return

    _wv_ready.wait(15)
    webview = _webview.get("mod")

    if webview:
        from . import server
        # pywebview 自己按 DPI 缩放，这里传逻辑像素即可，不能再乘一次
        win = webview.create_window(f"额度看板 {VERSION}", url, width=1000, height=880,
                                    min_size=(640, 420),
                                    background_color="#0c0d10",
                                    hidden=args.background)
        _window[0] = win

        def _probe():
            import time as _t
            if not os.environ.get("QUOTA_WINDOW_DEBUG"):
                return
            _t.sleep(3.0)
            try:
                info = win.evaluate_js(
                    "JSON.stringify({w:innerWidth,h:innerHeight,dpr:devicePixelRatio,"
                    "cols:getComputedStyle(document.getElementById('grid')).gridTemplateColumns})")
                (config.DATA / "window.log").write_text(str(info), encoding="utf-8")
            except Exception as e:
                (config.DATA / "window.log").write_text(f"ERR {e}", encoding="utf-8")

        threading.Thread(target=_probe, daemon=True).start()

        def on_closing():
            win.hide()
            return False  # 阻止真正关闭，缩到托盘

        win.events.closing += on_closing
        threading.Thread(target=run_tray, args=(url, stop_all), daemon=True).start()

        def watch_quit():
            server.QUIT.wait()
            try:
                win.destroy()
            except Exception:
                pass
            os._exit(0)

        threading.Thread(target=watch_quit, daemon=True).start()
        webview.start(debug=False, icon=str(icon_file()))
    else:
        threading.Thread(target=run_tray, args=(url, stop_all), daemon=True).start()
        if not args.background:
            webbrowser.open(url)
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            stop_all()


if __name__ == "__main__":
    main()