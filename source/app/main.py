"""入口：本地服务 + 托盘 + 窗口。"""
from __future__ import annotations

import argparse
import os
import pathlib
import sys
import threading
import time
import webbrowser

from . import config, i18n, runtime
from .motion import display_period, primary_display
from .version import VERSION

ROOT = pathlib.Path(__file__).resolve().parent
ICON_PATH = config.DATA / "window.ico"


_MUTEX = [None]


def already_running() -> bool:
    """同一用户只跑一个实例（自启 + 手动双击不会出现两个挂件）。"""
    import ctypes
    try:
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateMutexW.restype = ctypes.c_void_p
        k.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        _MUTEX[0] = k.CreateMutexW(None, 0, f"Local\\QuotaBoard-{config.INSTALL_ID}")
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


def _dashboard_size(dpi, work):
    left, top, right, bottom = work
    width = (right - left) * 96 // dpi
    height = (bottom - top) * 96 // dpi
    min_w, min_h = min(width, 376), min(height, 480)
    return (max(min_w, min(1000, width - 24)), max(min_h, min(880, height - 24)),
            min_w, min_h)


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
    return pathlib.Path(appdata) / "Microsoft/Windows/Start Menu/Programs/Startup" / f"QuotaBoard-{config.INSTALL_ID}.vbs"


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
    text = autostart_vbs()
    legacy = p.with_name("QuotaBoard.vbs")
    try:
        owns_legacy = p != legacy and legacy.read_bytes() == text.encode("utf-8")
    except OSError:
        owns_legacy = False
    if not on:
        p.unlink(missing_ok=True)
        if owns_legacy:
            legacy.unlink(missing_ok=True)
        return
    try:
        # 直接比较脚本字节，保留 CRLF。
        if p.is_file() and p.read_bytes() == text.encode("utf-8"):
            if owns_legacy:
                legacy.unlink(missing_ok=True)
            return
    except Exception:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    # newline=""：Windows 上不要把脚本里已经写好的 \r\n 再翻译成 \r\r\n。
    p.write_text(text, encoding="utf-8", newline="")
    if owns_legacy:
        legacy.unlink(missing_ok=True)


def _init_dpi_awareness() -> None:
    """在任何窗口/托盘/挂件创建之前统一设置每显示器 DPI 感知，避免尺寸与右键菜单错乱。"""
    if os.name != "nt":
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


_window_actions: dict = {}


def _dashboard_error(retry: bool = True) -> None:
    if os.name != "nt":
        return
    import ctypes
    if i18n.norm_lang(config.load().get("language")) == "en":
        message = ("Dashboard failed to load. Try opening it again from the tray." if retry else
                   "Desktop window unavailable. Check WebView2 and restart QuotaBoard.")
    else:
        message = ("主面板加载失败，请从托盘重新打开。" if retry else
                   "无法初始化桌面窗口，请检查 WebView2 后重新启动额度看板。")
    ctypes.windll.user32.MessageBoxW(None, message, "QuotaBoard", 0x10)


def _wait_for_layout(win, ready, url, timeout=8.0) -> bool:
    if not win.events.shown.wait(timeout):
        return False
    if ready.wait(timeout):
        return True
    # WebView2 treats a change to the session fragment alone as same-document navigation.
    base, _, fragment = url.partition("#")
    win.load_url(f"{base}?retry={time.monotonic_ns()}#{fragment}")
    return ready.wait(timeout)


def _wait_for_paint(win, timeout=.65) -> None:
    # Layout is already ready. A throttled WebView must not block the native reveal.
    painted = threading.Event()

    def request_frame():
        try:
            win.evaluate_js(
                "new Promise(done => requestAnimationFrame(() => "
                "requestAnimationFrame(() => done(true))))",
                callback=lambda _: painted.set(),
            )
        except Exception:
            painted.set()

    threading.Thread(target=request_frame, daemon=True).start()
    painted.wait(timeout)


def run_tray(url: str) -> None:
    import ctypes
    import pystray

    def _lang() -> str:
        try:
            return i18n.norm_lang(config.load().get("language"))
        except Exception:
            return "zh"

    def show(icon=None, item=None):
        threading.Thread(target=_window_actions["show"], daemon=True).start()

    def refresh(icon=None, item=None):
        def _do():
            import requests
            try:
                requests.post(f"{url}/api/refresh", json={"id": "all"}, timeout=5,
                              headers={"X-QuotaBoard-Session": runtime.API_SESSION})
            except Exception:
                pass
        threading.Thread(target=_do, daemon=True).start()

    def toggle_startup(icon, item):
        on = not item.checked
        set_autostart(on)
        config.update(lambda cfg: cfg.update(autostart=on))
        icon.update_menu()

    def quit_app(icon=None, item=None):
        _instant_hide_all_ui(icon)
        # 在菜单回调里 icon.stop() 会等这个回调返回，退出就被拖住。
        os._exit(0)

    def _build_menu(lang: str):
        t = i18n.tray_labels(lang)
        return pystray.Menu(
            pystray.MenuItem(t["open"], show, default=True),
            pystray.MenuItem(t["refresh"], refresh),
            pystray.MenuItem(t["autostart"], toggle_startup,
                             checked=lambda i: autostart_path().exists()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(t["quit"], quit_app),
        )

    icon_cls = pystray.Icon
    if os.name == "nt":
        from ctypes import wintypes
        from pystray._util import win32 as _pystray_win32

        class _WinTrayIcon(pystray.Icon):
            """修复 pystray 在 Windows 11 下右键菜单无法弹出或二次失效（KB135788）。"""

            def _on_notify(self, wparam, lparam):
                msg = lparam & 0xFFFF
                if msg in (_pystray_win32.WM_LBUTTONUP, 0x0203):  # WM_LBUTTONDBLCLK
                    self()
                elif msg in (_pystray_win32.WM_RBUTTONUP, 0x007B):  # WM_CONTEXTMENU
                    if not self._menu_handle:
                        self._update_menu()
                    if not self._menu_handle:
                        return
                    target_hwnd = self._menu_hwnd or self._hwnd
                    _pystray_win32.SetForegroundWindow(target_hwnd)
                    point = wintypes.POINT()
                    _pystray_win32.GetCursorPos(ctypes.byref(point))
                    hmenu, descriptors = self._menu_handle
                    index = _pystray_win32.TrackPopupMenuEx(
                        hmenu,
                        _pystray_win32.TPM_RIGHTALIGN
                        | _pystray_win32.TPM_BOTTOMALIGN
                        | _pystray_win32.TPM_RETURNCMD
                        | _pystray_win32.TPM_RIGHTBUTTON,
                        point.x,
                        point.y,
                        target_hwnd,
                        None,
                    )
                    # KB135788: 必须发送 WM_NULL 触发任务切换，避免菜单无法关闭或下次右键失效
                    _pystray_win32.PostMessage(target_hwnd, 0, 0, 0)
                    if index > 0:
                        descriptors[index - 1](self)

        icon_cls = _WinTrayIcon

    cur_lang = _lang()
    labels = i18n.tray_labels(cur_lang)
    icon = icon_cls(
        "quota-board", make_icon(), labels["title"],
        menu=_build_menu(cur_lang))
    _tray[0] = icon

    def _refresh_tray_lang(lang: str) -> None:
        try:
            t = i18n.tray_labels(lang)
            icon.title = t["title"]
            icon.menu = _build_menu(lang)
        except Exception:
            pass

    _window_actions["tray_lang"] = _refresh_tray_lang

    try:
        from .scheduler import scheduler
        scheduler.notify = lambda text, title=None: icon.notify(
            text, title or i18n.tray_labels(_lang())["title"]
        )
    except Exception:
        pass
    icon.run()


_window: list = [None]
_tray: list = [None]
_widget: list = [None]
_widget_lock = threading.Lock()


def _instant_hide_all_ui(icon=None) -> None:
    """退出前毫秒级隐藏托盘图标、主窗口和桌面挂件，避免界面残留拖慢体感。"""
    ic = icon if icon is not None else _tray[0]
    if ic is not None:
        try:
            ic.visible = False
        except Exception:
            pass
    fn = _window_actions.get("hide_instant")
    if callable(fn):
        try:
            fn()
        except Exception:
            pass
    w = _widget[0]
    if w is not None:
        try:
            w.hide_instant()
        except Exception:
            pass


def _start_widget() -> None:
    try:
        with _widget_lock:
            if _widget[0] is None and config.load()["widget"].get("enabled"):
                from .widget import DesktopWidget
                w = DesktopWidget()
                w.start()
                _widget[0] = w
    except Exception:
        pass


def _ensure_streams() -> None:
    """pythonw 下 sys.stdout/stderr 是 None，uvicorn 的日志写进去会直接崩。"""
    if sys.stdout is not None and sys.stderr is not None:
        return
    try:
        f = open(os.devnull, "a", encoding="utf-8", buffering=1)
    except Exception:
        return
    if sys.stdout is None:
        sys.stdout = f
    if sys.stderr is None:
        sys.stderr = f


def _mark_update_ready(args: argparse.Namespace) -> None:
    # The installer deletes the staging directory after the first acknowledgement.
    marker, args.update_ready = args.update_ready, None
    if not marker or marker.name != "ready" or not marker.parent.name.startswith(".quotaboard-update-"):
        return
    try:
        root = pathlib.Path(sys.executable).resolve().parent
        if marker.parent.resolve().parent == root:
            marker.touch(exist_ok=True)
    except OSError:
        # The installer handles missing acknowledgements via its rollback timeout.
        pass


def main() -> None:
    _init_dpi_awareness()
    ap = argparse.ArgumentParser()
    ap.add_argument("--headless", action="store_true", help="只跑服务，不开窗口和托盘")
    ap.add_argument("--background", action="store_true", help="只驻托盘，不打开看板窗口")
    ap.add_argument("--port", type=int, default=0)
    ap.add_argument("--update-ready", type=pathlib.Path, help=argparse.SUPPRESS)
    ap.add_argument("--autostart", choices=["on", "off"], help="写入/删除开机自启后退出")
    args = ap.parse_args()

    if not args.headless and not args.autostart and already_running():
        return
    try:
        config.secure_storage()
    except Exception:
        import ctypes
        if not args.background and not args.headless:
            ctypes.windll.user32.MessageBoxW(None, "无法保护或读取本地数据，请检查 Windows 用户、目录权限和配置文件。", "QuotaBoard", 0x10)
        sys.exit(1)
    _ensure_streams()
    if args.autostart:
        on = args.autostart == "on"
        set_autostart(on)
        config.update(lambda cfg: cfg.update(autostart=on))
        print(f"autostart={'on' if on else 'off'} -> {autostart_path()}")
        return


    try:
        listener = runtime.listen(args.port)
    except (OSError, ValueError) as exc:
        print(f"无法启动本地服务：{exc}", file=sys.stderr)
        sys.exit(1)
    url = f"http://127.0.0.1:{listener.getsockname()[1]}"
    dashboard_url = f"{url}/#session={runtime.API_SESSION}"

    if args.headless:
        print(f"额度看板运行在 {dashboard_url if sys.stdout.isatty() else url}  (Ctrl+C 退出)", flush=True)
        try:
            runtime.serve(listener)
        except KeyboardInterrupt:
            pass
        finally:
            from .scheduler import scheduler
            scheduler.stop()
        return

    def run_api():
        try:
            from .updater import ON_BEFORE_UPDATE_EXIT
            ON_BEFORE_UPDATE_EXIT[0] = _instant_hide_all_ui
            runtime.serve(listener)
        except Exception as exc:
            print(f"Local API failed: {type(exc).__name__}", file=sys.stderr, flush=True)
        finally:
            # A dead local server must not leave a navigable window on a released port.
            if not runtime.QUIT.is_set():
                _instant_hide_all_ui()
                os._exit(1)

    threading.Thread(target=run_api, daemon=True, name="local-api").start()

    # 开着自启时，每次启动都把入口重指到当前 exe（换了存放位置也能自愈）
    startup_settings = config.load()
    try:
        if startup_settings.get("autostart"):
            set_autostart(True)
    except OSError:
        pass

    def _auto_check_update():
        try:
            time.sleep(2.2)
            if config.load().get("auto_update", True):
                from .updater import updater
                updater.check()
        except Exception:
            pass

    services_lock = threading.Lock()
    services_started = False

    def schedule_widget():
        threading.Thread(target=_start_widget, daemon=True).start()

    def start_desktop_services():
        nonlocal services_started
        with services_lock:
            if services_started:
                return
            services_started = True
        runtime.ON_WIDGET_CHANGE[0] = schedule_widget
        threading.Thread(target=_auto_check_update, daemon=True).start()
        threading.Thread(target=run_tray, args=(url,), daemon=True).start()
        if startup_settings["widget"].get("enabled"):
            schedule_widget()

    def watch_quit():
        runtime.QUIT.wait()
        _instant_hide_all_ui()
        os._exit(0)

    threading.Thread(target=watch_quit, daemon=True).start()
    if args.background:
        # WinForms calls Show even for hidden windows. Wait on the UI thread
        # until the tray requests a dashboard, without creating a native form.
        open_requested = threading.Event()
        _window_actions["show"] = open_requested.set
        start_desktop_services()
        _mark_update_ready(args)
        open_requested.wait()
        startup_settings = config.load()

    try:
        import webview
    except Exception:
        webview = None

    if webview:

        def _native_form(win_obj):
            native = getattr(win_obj, "native", None)
            if native is None:
                try:
                    from webview.platforms.winforms import BrowserView
                    native = BrowserView.instances.get(getattr(win_obj, "uid", None))
                except Exception:
                    native = None
            return native

        def _hwnd(win_obj) -> int:
            try:
                native = _native_form(win_obj)
                if native is not None and hasattr(native, "Handle"):
                    return int(native.Handle.ToInt64())
            except Exception:
                pass
            return 0

        _fade_lock = threading.Lock()
        _fade_gen = [0]
        layout_ready = threading.Event()
        page_painted = threading.Event()
        reveal_lock = threading.Lock()
        closed = threading.Event()

        def _set_opacity(win_obj, alpha: float) -> bool:
            if os.name != "nt":
                return False
            native = _native_form(win_obj)
            if native is None:
                return False
            val = max(0.0, min(1.0, float(alpha)))
            try:
                import System
                if native.InvokeRequired:
                    native.Invoke(System.Action(lambda: setattr(native, "Opacity", val)))
                else:
                    native.Opacity = val
                return True
            except Exception:
                return False

        def _cloak_window(win_obj, cloaked: bool) -> None:
            hwnd = _hwnd(win_obj)
            if hwnd:
                try:
                    import ctypes
                    value = ctypes.c_int(cloaked)
                    ctypes.windll.dwmapi.DwmSetWindowAttribute(
                        ctypes.c_void_p(hwnd), 13, ctypes.byref(value), ctypes.sizeof(value)
                    )
                except (AttributeError, OSError):
                    pass

        def _fade_window(win_obj, start_a: float, end_a: float, duration: float = 0.13, on_done=None) -> None:
            with _fade_lock:
                _fade_gen[0] += 1
                gen = _fade_gen[0]

            def _run():
                try:
                    period = display_period(_hwnd(win_obj))
                    start = time.perf_counter()
                    delta = end_a - start_a
                    while True:
                        with _fade_lock:
                            if _fade_gen[0] != gen:
                                return
                        elapsed = time.perf_counter() - start
                        if elapsed >= duration:
                            break
                        t = elapsed / duration
                        eased = 1.0 - (1.0 - t) ** 3 if delta > 0 else t * t * (3.0 - 2.0 * t)
                        if not _set_opacity(win_obj, start_a + delta * eased):
                            break
                        deadline = start + min(duration, (int(elapsed / period) + 1) * period)
                        time.sleep(max(0, deadline - time.perf_counter()))
                    with _fade_lock:
                        if _fade_gen[0] != gen:
                            return
                    _set_opacity(win_obj, end_a)
                    if callable(on_done):
                        on_done()
                except Exception:
                    try:
                        _set_opacity(win_obj, 1.0)
                    except Exception:
                        pass

            threading.Thread(target=_run, daemon=True).start()

        def _show_window_fade() -> None:
            if not reveal_lock.acquire(blocking=False):
                return
            try:
                closed.clear()
                win_obj = _window[0]
                if not _wait_for_layout(win_obj, layout_ready, dashboard_url):
                    raise TimeoutError("Desktop layout unavailable")
                if not closed.is_set():
                    _reveal_window(win_obj)
            except Exception:
                start_desktop_services()
                if not closed.is_set():
                    _dashboard_error()
            finally:
                reveal_lock.release()

        def _reveal_window(win_obj) -> None:
            native = _native_form(win_obj)
            if os.name == "nt":
                from .window_frame import restore_if_minimized
                restore_if_minimized(_hwnd(win_obj))
                if native is not None and native.Visible and page_painted.is_set():
                    win_obj.show()
                    _fade_window(win_obj, float(native.Opacity), 1.0, 0.12)
                    return
            _set_opacity(win_obj, 0.0)
            win_obj.show()
            _set_corner_preference(win_obj, 1 if _win_state["maximized"] else 2)
            _set_opacity(win_obj, 0.0)
            _cloak_window(win_obj, False)
            if not page_painted.is_set():
                _wait_for_paint(win_obj)
                page_painted.set()
            if not closed.is_set():
                _fade_window(win_obj, 0.0, 1.0, 0.16)
            start_desktop_services()
            _mark_update_ready(args)

        def _hide_window_fade() -> None:
            closed.set()
            win_obj = _window[0]
            if not win_obj:
                return

            def _finish_hide():
                try:
                    win_obj.hide()
                except Exception:
                    pass

            _fade_window(win_obj, 1.0, 0.0, 0.15, on_done=_finish_hide)

        def _hide_window_instant() -> None:
            win_obj = _window[0]
            if not win_obj or os.name != "nt":
                return
            hwnd = _hwnd(win_obj)
            if hwnd:
                try:
                    import ctypes
                    ctypes.windll.user32.ShowWindow(ctypes.c_void_p(hwnd), 0)
                except Exception:
                    pass

        _window_actions["hide_instant"] = _hide_window_instant

        def _set_corner_preference(win_obj, pref: int) -> None:
            if os.name != "nt":
                return
            hwnd = _hwnd(win_obj)
            if not hwnd:
                return
            try:
                import ctypes
                val = ctypes.c_int(pref)
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    ctypes.c_void_p(hwnd), 33, ctypes.byref(val), ctypes.sizeof(val)
                )
            except Exception:
                pass

        _INIT_LOGICAL_W, _INIT_LOGICAL_H, _MIN_LOGICAL_W, _MIN_LOGICAL_H = 1000, 880, 376, 480
        if os.name == "nt":
            _, _, dpi, work = primary_display()
            _INIT_LOGICAL_W, _INIT_LOGICAL_H, _MIN_LOGICAL_W, _MIN_LOGICAL_H = _dashboard_size(dpi, work)
        _VALID_EDGES = frozenset(("n", "s", "e", "w", "nw", "ne", "sw", "se"))
        _win_state = {"maximized": False, "resizing": False, "sized_once": False}
        _resize_lock = threading.Lock()

        def _run_resize_loop(hwnd: int, edge: str) -> None:
            try:
                import ctypes

                class _POINT(ctypes.Structure):
                    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

                class _RECT(ctypes.Structure):
                    _fields_ = [
                        ("left", ctypes.c_long),
                        ("top", ctypes.c_long),
                        ("right", ctypes.c_long),
                        ("bottom", ctypes.c_long),
                    ]

                u32 = ctypes.windll.user32
                vk = 0x02 if u32.GetSystemMetrics(23) else 0x01  # SM_SWAPBUTTON
                start_pt = _POINT()
                rect = _RECT()
                if not u32.GetCursorPos(ctypes.byref(start_pt)):
                    return
                if not u32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(rect)):
                    return
                try:
                    scale = max(1.0, u32.GetDpiForWindow(ctypes.c_void_p(hwnd)) / 96.0)
                except Exception:
                    scale = dpi_scale()
                min_w = int(round(_MIN_LOGICAL_W * scale))
                min_h = int(round(_MIN_LOGICAL_H * scale))

                sx, sy = start_pt.x, start_pt.y
                l, t, r, b = rect.left, rect.top, rect.right, rect.bottom
                last = (l, t, r, b)
                pt = _POINT()
                flags = 0x0004 | 0x0010  # SWP_NOZORDER | SWP_NOACTIVATE
                period = display_period(hwnd)

                while (
                    not _win_state["maximized"]
                    and u32.IsWindow(ctypes.c_void_p(hwnd))
                    and (u32.GetAsyncKeyState(vk) & 0x8000)
                ):
                    if u32.GetCursorPos(ctypes.byref(pt)):
                        dx = pt.x - sx
                        dy = pt.y - sy
                        nl, nt, nr, nb = l, t, r, b
                        if "w" in edge:
                            nl = min(l + dx, r - min_w)
                        if "e" in edge:
                            nr = max(r + dx, l + min_w)
                        if "n" in edge:
                            nt = min(t + dy, b - min_h)
                        if "s" in edge:
                            nb = max(b + dy, t + min_h)
                        cur = (nl, nt, nr, nb)
                        if cur != last:
                            u32.SetWindowPos(
                                ctypes.c_void_p(hwnd), None,
                                nl, nt, nr - nl, nb - nt, flags,
                            )
                            last = cur
                    time.sleep(period)
            except Exception:
                pass
            finally:
                with _resize_lock:
                    _win_state["resizing"] = False

        class _WindowApi:
            """暴露给前端的窗口控制接口；不能在实例上挂载 Window 对象，避免 pywebview 递归反射崩溃。"""

            def dashboard_ready(self) -> None:
                layout_ready.set()

            def minimize(self) -> None:
                win_obj = _window[0]
                if win_obj:
                    win_obj.minimize()

            def toggle_maximize(self) -> dict:
                win_obj = _window[0]
                if not win_obj:
                    return {"maximized": False}
                native = _native_form(win_obj)
                maximized = (int(native.WindowState) == 2 if os.name == "nt" and native is not None
                             else _win_state["maximized"])
                if maximized:
                    win_obj.restore()
                else:
                    win_obj.maximize()
                return {"maximized": not maximized}

            def close(self) -> None:
                _hide_window_fade()

            def open_url(self, target_url: str) -> None:
                if isinstance(target_url, str) and target_url.startswith(("https://", "http://")):
                    threading.Thread(
                        target=webbrowser.open, args=(target_url,), daemon=True
                    ).start()

            def start_resize(self, edge: str) -> None:
                win_obj = _window[0]
                if (
                    os.name != "nt"
                    or not win_obj
                    or _win_state["maximized"]
                    or edge not in _VALID_EDGES
                ):
                    return
                hwnd = _hwnd(win_obj)
                if not hwnd:
                    return
                with _resize_lock:
                    if _win_state["resizing"]:
                        return
                    _win_state["resizing"] = True
                threading.Thread(
                    target=_run_resize_loop, args=(hwnd, edge), daemon=True
                ).start()

        win_api = _WindowApi()
        init_lang = i18n.norm_lang(startup_settings.get("language"))
        init_title = i18n.tray_labels(init_lang)["title"]
        # pywebview 自己按 DPI 缩放，这里传逻辑像素即可，不能再乘一次
        win = webview.create_window(f"{init_title} {VERSION}", dashboard_url,
                                    width=_INIT_LOGICAL_W, height=_INIT_LOGICAL_H,
                                    min_size=(_MIN_LOGICAL_W, _MIN_LOGICAL_H),
                                    background_color="#090714",
                                    frameless=True,
                                    easy_drag=False,
                                    shadow=True,
                                    js_api=win_api,
                                    hidden=True)
        _window[0] = win
        _window_actions["show"] = _show_window_fade

        def _apply_language(lang: str) -> None:
            try:
                t = i18n.tray_labels(lang)
                win.set_title(f"{t['title']} {VERSION}")
            except Exception:
                pass
            fn = _window_actions.get("tray_lang")
            if callable(fn):
                fn(lang)

        runtime.ON_LANGUAGE_CHANGE[0] = _apply_language

        def on_shown():
            _set_corner_preference(win, 2)
            # 去掉 WinForms 边框后恢复按工作区计算的逻辑尺寸。
            if not _win_state["sized_once"] and not _win_state["maximized"]:
                _win_state["sized_once"] = True
                try:
                    if abs(win.width - _INIT_LOGICAL_W) > 4 or abs(win.height - _INIT_LOGICAL_H) > 4:
                        win.resize(_INIT_LOGICAL_W, _INIT_LOGICAL_H)
                except Exception:
                    pass

        def on_maximized():
            _win_state["maximized"] = True
            _set_corner_preference(win, 1)
            try:
                win.run_js("window.__setMaximized && window.__setMaximized(true)")
            except Exception:
                pass

        def on_restored():
            _win_state["maximized"] = False
            _set_corner_preference(win, 2)
            try:
                win.run_js("window.__setMaximized && window.__setMaximized(false)")
            except Exception:
                pass

        # WinForms briefly shows a hidden window during its initialization.
        # Keep that native bootstrap off the compositor until the dashboard is ready.
        def before_show():
            _cloak_window(win, True)
            if os.name == "nt" and (hwnd := _hwnd(win)):
                from .window_frame import install_frame
                install_frame(hwnd)

        win.events.before_show += before_show
        win.events.shown += on_shown
        win.events.maximized += on_maximized
        win.events.restored += on_restored

        def _probe():
            time.sleep(3.0)
            try:
                info = win.evaluate_js(
                    "JSON.stringify({w:innerWidth,h:innerHeight,dpr:devicePixelRatio,"
                    "cols:getComputedStyle(document.getElementById('grid')).gridTemplateColumns})")
                (config.DATA / "window.log").write_text(str(info), encoding="utf-8")
            except Exception as e:
                (config.DATA / "window.log").write_text(f"ERR {e}", encoding="utf-8")

        if os.environ.get("QUOTA_WINDOW_DEBUG"):
            threading.Thread(target=_probe, daemon=True).start()

        def on_closing():
            _hide_window_fade()
            return False  # 阻止真正关闭，淡出后缩到托盘

        win.events.closing += on_closing
        try:
            webview.start(func=_show_window_fade, debug=False, icon=str(icon_file()))
        except Exception as exc:
            print(f"Desktop startup failed: {type(exc).__name__}", file=sys.stderr)
            _dashboard_error(retry=False)
            sys.exit(1)
    else:
        _dashboard_error(retry=False)
        sys.exit(1)


if __name__ == "__main__":
    main()
