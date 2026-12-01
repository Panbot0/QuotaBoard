"""桌面挂件：贴桌面底层、吸附右侧、可上下拖动的双环用量图标。

外环 = 周期额度（周/月），内环 = 小时额度；剩余低于 25% 变橙色。
"""
from __future__ import annotations

import ctypes
import os
import pathlib
import threading
import time
import tkinter as tk
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageTk

from . import config

KEY_BG = "#010203"
GREEN = "#63c08c"
ORANGE = "#e0913c"
RED = "#e5534b"
TRACK = "#1d1e21"
CORE_ALPHA = 0.50                            # 内圈月额度圆盘的透明度
TEXT = "#e6e8ec"
DIM = "#8b929e"
PANEL = "#15171c"

DOMAINS = {
    "codex": "openai.com",
    "grok": "x.ai",
    "gemini": "gemini.google.com",
    "deepseek": "deepseek.com",
    "volc": "volcengine.com",
    "aliyun": "aliyun.com",
}
ORDER = ["codex", "grok", "gemini", "deepseek", "volc", "aliyun"]

# 视觉配平：同样塞进方框时，描边圆环(Grok)与实心块(DeepSeek)看起来更重，按比例缩一点
LOGO_SCALE = {"codex": 1.00, "grok": 1.75, "gemini": 0.86,
              "deepseek": 0.84, "volc": 0.92, "aliyun": 1.15}

HWND_BOTTOM = 1
GW_HWNDPREV = 3
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000

WH_MOUSE_LL = 14
WM_MOUSEMOVE, WM_LBUTTONDOWN, WM_LBUTTONUP = 0x0200, 0x0201, 0x0202


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                ("r", ctypes.c_long), ("b", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [("pt", _POINT), ("mouseData", ctypes.c_ulong), ("flags", ctypes.c_ulong),
                ("time", ctypes.c_ulong), ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong))]


# ---------------------------------------------------------------- logo
def _whiten(im: Image.Image) -> Image.Image:
    im = im.convert("RGBA")
    alpha = im.getchannel("A")
    if alpha.getextrema()[0] < 200:          # 透明底：留着 alpha，染成白色
        out = Image.new("RGBA", im.size, (255, 255, 255, 0))
        out.putalpha(alpha)
        return out
    lum = im.convert("L")                    # 白底：亮度反相当 alpha
    inv = Image.eval(lum, lambda v: 255 - v)
    out = Image.new("RGBA", im.size, (255, 255, 255, 0))
    out.putalpha(inv)
    return out


_logo_memo: dict[tuple, Image.Image] = {}


def _centroid(im: Image.Image) -> tuple[float, float]:
    a = im.getchannel("A")
    w, h = im.size
    px = a.load()
    sx = sy = m = 0
    for y in range(h):
        for x in range(w):
            v = px[x, y]
            if v:
                sx += x * v
                sy += y * v
                m += v
    return (sx / m, sy / m) if m else (w / 2, h / 2)


def _center_by_centroid(im: Image.Image) -> Image.Image:
    """把墨迹重心挪到正中，描边图形才不会看着偏。"""
    cx, cy = _centroid(im)
    w, h = im.size
    half = int(max(cx, w - cx, cy, h - cy)) + 1
    out = Image.new("RGBA", (2 * half, 2 * half), (0, 0, 0, 0))
    out.paste(im, (int(round(half - cx)), int(round(half - cy))))
    return out


def logo_image(pid: str, px: int) -> Image.Image | None:
    folder = config.DATA / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / f"{pid}.png"
    local = pathlib.Path(__file__).resolve().parent / "assets" / f"{pid}.png"
    try:
        if not cache.exists() and local.exists():
            im = Image.open(local).convert("RGBA")
            lum = im.convert("L")
            out = Image.new("RGBA", im.size, (255, 255, 255, 0))
            out.putalpha(lum)
            bbox = out.getbbox()
            (out.crop(bbox) if bbox else out).save(cache)
        if not cache.exists():
            domain = DOMAINS.get(pid, "")
            if not domain:
                return None
            r = requests.get(f"https://www.google.com/s2/favicons?domain={domain}&sz=128",
                             headers={"User-Agent": "Mozilla/5.0"}, timeout=12)
            if r.status_code != 200 or not r.content:
                return None
            import io
            im = Image.open(io.BytesIO(r.content))
            _whiten(im).save(cache)
        key = (pid, px)
        if key in _logo_memo:
            return _logo_memo[key]
        im = Image.open(cache).convert("RGBA")
        bbox = im.getbbox()
        if bbox:
            im = im.crop(bbox)
        im = _center_by_centroid(im)
        # 按框等比缩放：小的源图（比如 32px 的 favicon）也要放大，否则 4 倍超采样后会缩成几个像素
        k = min(px / float(im.width), px / float(im.height))
        im = im.resize((max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS)
        canvas = Image.new("RGBA", (px, px), (0, 0, 0, 0))
        canvas.alpha_composite(im, ((px - im.width) // 2, (px - im.height) // 2))
        _logo_memo[key] = canvas
        return canvas
    except Exception:
        return None


# ---------------------------------------------------------------- 数据映射
def _split(r: dict) -> tuple[dict | None, dict | None, dict | None]:
    """返回 (内环=短周期, 外环=周, 内圆=月)。

    火山同时有 5 小时 / 本周 / 本月三个窗口：内环取 5 小时、外环取本周、
    月额度单独画在内圈里；只有周和月同时存在时才把月当第三层，避免和阿里这种
    只有月额度的服务商重复画两遍。
    """
    hourly = weekly = monthly = daily = None

    def hotter(a: dict | None, b: dict) -> dict:
        if a is None:
            return b
        return a if (a.get("used") or 0) >= (b.get("used") or 0) else b

    for w in r.get("windows") or []:
        label = w.get("label") or ""
        if "小时" in label or "分钟" in label:
            hourly = hotter(hourly, w)
        elif "周" in label or "7 天" in label:
            weekly = hotter(weekly, w)
        elif "月" in label:
            monthly = hotter(monthly, w)
        elif "天" in label or "日" in label:
            daily = hotter(daily, w)
        else:                                 # Gemini 这种按模型分的 5h 桶
            hourly = hotter(hourly, w)
    outer = weekly or monthly or daily
    core = monthly if (weekly and monthly) else None
    return hourly, outer, core


def _fmt_left(ts: float | None) -> str:
    if not ts:
        return ""
    d = ts - time.time()
    if d <= 0:
        return "已重置"
    h, m = int(d // 3600), int(d % 3600 // 60)
    if h >= 24:
        return f"{h // 24}天{h % 24}小时后重置"
    if h >= 1:
        return f"{h}小时{m:02d}分后重置"
    return f"{m}分钟后重置"


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(fg: str, bg: str, a: float) -> tuple[int, int, int]:
    """把 fg 以透明度 a 叠在 bg 上的等效颜色（Tk 画布不支持真 alpha，先算好）。"""
    f, b = _rgb(fg), _rgb(bg)
    return tuple(round(f[i] * a + b[i] * (1 - a)) for i in range(3))


def render_icon(size: int, pid: str, hourly: dict | None, weekly: dict | None,
                monthly: dict | None = None, err: bool = False) -> Image.Image:
    """整枚图标（双环 + logo）先用 4 倍尺寸画，再 LANCZOS 缩回，边缘才平滑。"""
    SS = 4
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2.0

    def rem_of(item: dict | None) -> float | None:
        if not item:
            return None
        return 100 - (item.get("used") or 0)

    # 订阅（外圈长周期）用光时，整枚换成红色系：外圈整圈半透明红，
    # 内圈短周期还有余量就把「已消耗」画成淡红、「未消耗」画成更实的红。
    outer_rem = rem_of(weekly)
    dead = outer_rem is not None and outer_rem <= 0.4

    def ring(rad_frac: float, wid_frac: float, item: dict | None, inner: bool) -> None:
        rad = size * rad_frac * SS
        wid = max(1, int(round(size * wid_frac * SS)))
        box = (c - rad, c - rad, c + rad, c + rad)
        d.ellipse(box, outline=TRACK, width=wid)
        if not item:
            return
        rem = 100 - (item.get("used") or 0)

        if dead:
            if not inner:
                d.ellipse(box, outline=_mix(RED, TRACK, 0.55), width=wid)
                return
            d.ellipse(box, outline=_mix(RED, TRACK, 0.32), width=wid)   # 已消耗：淡红整圈
            if rem > 0.4:
                col = _mix(RED, TRACK, 0.95)                            # 未消耗：更实的红
                if rem >= 99.5:
                    d.ellipse(box, outline=col, width=wid)
                else:
                    d.arc(box, -90, -90 + 360 * rem / 100, fill=col, width=wid)
            return

        if rem <= 0.4:                      # 短周期用光：顶端点一颗橙点
            dr = max(1.0, size * 0.055 * SS)
            d.ellipse((c - dr, c - rad - dr, c + dr, c - rad + dr), fill=ORANGE)
            return
        col = ORANGE if rem <= 25 else GREEN
        if rem >= 99.5:
            d.ellipse(box, outline=col, width=wid)
        else:
            d.arc(box, -90, -90 + 360 * rem / 100, fill=col, width=wid)

    def liquid(item: dict | None) -> None:
        """月额度：内圈里的半透明圆盘，满额是满圆，消耗时水位从顶部往下退。"""
        if not item:
            return
        rem = max(0.0, min(100.0, 100 - (item.get("used") or 0)))
        if rem <= 0:
            return
        rad = size * (13.5 / 46) * SS - 1.2 * SS     # 贴住内环内侧，留一点缝
        if rad <= 1:
            return
        box = (c - rad, c - rad, c + rad, c + rad)
        shape = Image.new("L", (S, S), 0)
        ImageDraw.Draw(shape).ellipse(box, fill=255)
        if rem < 99.5:
            level = c + rad - 2 * rad * rem / 100.0   # 剩余越少，水位越低
            clip = Image.new("L", (S, S), 0)
            ImageDraw.Draw(clip).rectangle((0, int(round(level)), S, S), fill=255)
            shape = ImageChops.multiply(shape, clip)
        col = ORANGE if rem <= 25 else GREEN
        layer = Image.new("RGBA", (S, S), _rgb(col) + (0,))
        layer.putalpha(shape.point(lambda v: int(v * CORE_ALPHA)))
        im.alpha_composite(layer)

    ring(21.5 / 46, 3.6 / 46, weekly, False)
    ring(15 / 46, 3.0 / 46, hourly, True)
    liquid(monthly)
    logo = logo_image(pid, int(size * 0.37 * SS * LOGO_SCALE.get(pid, 1.0)))
    if logo:
        im.alpha_composite(logo, (int(c - logo.width / 2), int(c - logo.height / 2)))
    if err:
        r = size * 0.10 * SS
        d.ellipse((S - 2 * r, S - 2 * r, S, S), fill="#e5645c")
    return im.resize((size, size), Image.LANCZOS)


class DesktopWidget(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="desktop-widget")
        self.root: tk.Tk | None = None
        self.canvas: tk.Canvas | None = None
        self.scale = 1.0
        self.items: list[str] = []          # 当前显示的 provider id
        self._icons: dict[tuple, ImageTk.PhotoImage] = {}
        self.tip: tk.Toplevel | None = None
        self.tip_pid: str | None = None
        self.drag: dict | None = None
        self._btn_down = False
        self.visible = False
        self.size = 64
        self.gap = 10
        self.width = 84
        self.height = 200

    def _metrics(self) -> tuple:
        """按本机 DPI、分辨率、刷新率算尺寸与轮询节奏。"""
        u = ctypes.windll.user32
        hdc = u.GetDC(0)
        hz = ctypes.windll.gdi32.GetDeviceCaps(hdc, 116) or 60
        u.ReleaseDC(0, hdc)
        sw, sh = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        dpi = u.GetDpiForSystem() or 96
        scale = max(1.0, dpi / 96.0)
        # 以 2160 高为基准：本机取 1.0 不变，1080p 缩到 0.9，更高分辨率最多放大 10%
        res = max(0.90, min(1.10, (min(sw, sh) / 2160.0) ** 0.20))
        self.hz = int(hz)
        self.active_ms = max(8, min(33, round(2000.0 / hz)))  # 约两帧
        self.idle_ms = 100
        self.scale = scale * res
        self.size = int(46 * self.scale)
        self.gap = int(7 * self.scale)
        self.width = int(56 * self.scale)
        return (sw, sh, dpi, int(hz))

    def _work(self) -> tuple[int, int]:
        """工作区上下边界，扣掉任务栏。"""
        class _R(ctypes.Structure):
            _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                        ("r", ctypes.c_long), ("b", ctypes.c_long)]
        rc = _R()
        try:
            ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rc), 0)
            if rc.b > rc.t:
                return rc.t, rc.b
        except Exception:
            pass
        return 0, self.root.winfo_screenheight()

    def _dbg(self, msg: str) -> None:
        if not os.environ.get("QUOTA_WIDGET_DEBUG"):
            return
        try:
            with open(config.DATA / "widget.log", "a", encoding="utf-8") as f:
                f.write(time.strftime("%H:%M:%S ") + msg + chr(10))
        except Exception:
            pass

    # ---------------------------------------------------- 线程入口
    def run(self) -> None:
        self._dbg("thread start")
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.root.configure(bg=KEY_BG)
        try:
            self.root.attributes("-transparentcolor", KEY_BG)
        except Exception:
            pass
        self._screen_sig = self._metrics()

        self.canvas = tk.Canvas(self.root, bg=KEY_BG, highlightthickness=0,
                                width=self.width, height=int(180 * self.scale))
        self.canvas.pack()
        self._start_poll()

        self._place()
        self._dbg(f"place {self.root.geometry()} hwnd={self._hwnd()}")
        self.root.after(300, self._tick)
        try:
            self.root.mainloop()
        except Exception:
            pass

    # ---------------------------------------------------- 窗口位置
    def _place(self) -> None:
        cfg = config.load()
        y = (cfg.get("widget") or {}).get("y")
        sw = self.root.winfo_screenwidth()
        top, bottom = self._work()
        x = sw - self.width - int(6 * self.scale)
        if os.environ.get("QUOTA_WIDGET_X"):
            x = int(os.environ["QUOTA_WIDGET_X"])
        if y is None:
            y = max(top + 40, (top + bottom - int(180 * self.scale)) // 2)
        y = max(top, min(int(y), bottom - self.height))
        self.root.geometry(f"{self.width}x{self.height}+{x}+{y}")

    def _hwnd(self) -> int:
        try:
            return int(self.root.wm_frame(), 16)
        except Exception:
            return 0

    SKIP_CLASSES = {"WorkerW", "Progman", "SHELLDLL_DefView", "SysListView32",
                    "Shell_TrayWnd", "ProgmanBack", "Windows.UI.Core.CoreWindow"}

    def _lowest_app_window(self, u) -> int:
        pm = u.FindWindowW("Progman", None)
        w = u.GetWindow(pm, GW_HWNDPREV) if pm else 0
        guard = 0
        while w and guard < 30:
            buf = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(w, buf, 128)
            if buf.value not in self.SKIP_CLASSES:
                return w
            w = u.GetWindow(w, GW_HWNDPREV)
            guard += 1
        return 0

    def _to_bottom(self) -> None:
        """落在壁纸之上、所有应用窗口之下。"""
        hwnd = self._hwnd()
        if not hwnd:
            return
        u = ctypes.windll.user32
        try:
            ex = u.GetWindowLongW(hwnd, GWL_EXSTYLE)
            u.SetWindowLongW(hwnd, GWL_EXSTYLE, ex | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)
        except Exception:
            pass
        target = self._lowest_app_window(u)
        if target and target != hwnd:
            u.SetWindowPos(hwnd, target, 0, 0, 0, 0,
                           SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)
        else:
            u.SetWindowPos(hwnd, HWND_BOTTOM, 0, 0, 0, 0,
                           SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)

    # ---------------------------------------------------- 鼠标（轮询）
    def _start_poll(self) -> None:
        """低层钩子回调在 Tk 消息循环里重入会崩，所以改用 30ms 轮询。"""
        self._btn_down = False
        self.root.after(30, self._poll)

    def _rect(self) -> tuple[int, int, int, int]:
        """屏幕上的真实矩形；Tk 的 winfo_* 在改尺寸瞬间会返回旧值。"""
        hwnd = self._hwnd()
        if hwnd:
            r = _RECT()
            if ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(r)):
                return r.l, r.t, r.r - r.l, r.b - r.t
        return self.root.winfo_x(), self.root.winfo_y(), self.width, self.height

    def _near(self, x: int, y: int, pad: int = 140) -> bool:
        try:
            wx, wy, ww, wh = self._rect()
        except Exception:
            return False
        return (wx - pad <= x <= wx + ww + pad
                and wy - pad <= y <= wy + wh + pad)

    def _poll(self) -> None:
        pt = _POINT()
        try:
            u = ctypes.windll.user32
            btn = bool(u.GetAsyncKeyState(0x01) & 0x8000)
            pt = _POINT()
            u.GetCursorPos(ctypes.byref(pt))
            idx = self._hit(pt.x, pt.y)
            if btn and not self._btn_down:
                self._btn_down = True
                if idx is not None:
                    self._dbg(f"START pt=({pt.x},{pt.y}) rect={self._rect()} idx={idx}")
                    self.drag = {"screen_y": pt.y, "win_y": self._rect()[1],
                                 "moved": False, "idx": idx}
                    self._hide_tip()
            elif not btn and self._btn_down:
                self._btn_down = False
                if self.drag:
                    self._finish_drag()
            elif btn and self.drag:
                self._drag_to(pt.y)
            elif not self.drag:
                self._set_hover(idx)
        except Exception as e:
            self._dbg(f"poll error {type(e).__name__}: {e}")
        busy = bool(self.drag) or (self.tip is not None) or self._near(pt.x, pt.y)
        self.root.after(self.active_ms if busy else self.idle_ms, self._poll)

    def _hit(self, x: int, y: int) -> int | None:
        """屏幕坐标 -> 图标序号；只看图标方块，不占整列。"""
        if not self.visible or not self.items:
            return None
        wx, wy, ww, wh = self._rect()
        if not (wx <= x <= wx + ww):
            return None
        rel = y - wy - self.gap // 2
        if rel < 0:
            return None
        step = self.size + self.gap
        idx, off = divmod(rel, step)
        if 0 <= idx < len(self.items) and off <= self.size and y <= wy + wh + 2:
            return int(idx)
        return None

    def _drag_to(self, y: int) -> None:
        dy = y - self.drag["screen_y"]
        if abs(dy) > 2:
            self.drag["moved"] = True
        ny = self.drag["win_y"] + dy
        top, bottom = self._work()
        ny = max(top, min(ny, bottom - self.height))
        self.root.geometry(f"{self.width}x{self.height}+{self._rect()[0]}+{ny}")

    def _finish_drag(self) -> None:
        d = self.drag
        self._dbg(f"FINISH moved={d and d.get('moved')} y={self._rect()[1]}")
        self.drag = None
        if not d:
            return
        if d["moved"]:
            cfg = config.load()
            cfg.setdefault("widget", {})["y"] = self._rect()[1]
            config.save(cfg)
            return
        idx = d["idx"]
        if idx is not None and idx < len(self.items):
            from .scheduler import scheduler
            scheduler.refresh(self.items[idx])

    def _set_hover(self, idx: int | None) -> None:
        if idx is None:
            self._hide_tip()
        elif idx < len(self.items):
            self._show_tip(self.items[idx], idx)

    def _hide_tip(self) -> None:
        if self.tip:
            self.tip.destroy()
            self.tip = None
            self.tip_pid = None

    def _show_tip(self, pid: str, idx: int) -> None:
        from .scheduler import scheduler
        r = scheduler.state()["results"].get(pid)
        if not r:
            return
        signature = (pid, r.get("fetched_at"))
        if self.tip and self.tip_pid == pid and getattr(self, "_tip_sig", None) == signature:
            return
        self._hide_tip()
        self._tip_sig = signature
        self.tip_pid = pid

        s = self.scale
        tip = tk.Toplevel(self.root)
        tip.overrideredirect(True)
        tip.configure(bg="#2a2e36")
        try:
            tip.attributes("-topmost", True)
        except Exception:
            pass
        frame = tk.Frame(tip, bg=PANEL, padx=int(8 * s), pady=int(6 * s))
        frame.pack(padx=1, pady=1)
        f_title = ("Microsoft YaHei UI", int(8.5 * s), "bold")
        f_body = ("Microsoft YaHei UI", int(8 * s))

        head = r.get("name", pid)
        if r.get("plan"):
            head += f"  ·  {r['plan']}"
        tk.Label(frame, text=head, bg=PANEL, fg=TEXT, font=f_title,
                 anchor="w").pack(fill="x")

        rows = []
        # 悬停窗列出该家全部窗口（按后端顺序，最多 4 条），不只取内/外环那两条
        for w in (r.get("windows") or [])[:4]:
            rem = 100 - (w.get("used") or 0)
            hint = _fmt_left(w.get("reset_at")) or (w.get("note") or "")
            rows.append((str(w.get("label") or "额度"),
                         f"剩余 {rem:.0f}%" + (f"  {hint}" if hint else "")))
        for label, hint in rows:
            tk.Label(frame, text=label, bg=PANEL, fg=DIM, font=f_body,
                     anchor="w").pack(fill="x", pady=(int(3 * s), 0))
            tk.Label(frame, text=hint, bg=PANEL, fg=TEXT, font=f_body,
                     anchor="w").pack(fill="x")
        for b in r.get("balances") or []:
            tk.Label(frame, text=f"{b['label']}  {b['amount']} {b['currency']}",
                     bg=PANEL, fg=TEXT, font=f_body, anchor="w").pack(fill="x", pady=(int(3 * s), 0))
        if r.get("error"):
            tk.Label(frame, text=r["error"][:60], bg=PANEL, fg="#e5645c", font=f_body,
                     anchor="w", wraplength=int(170 * s), justify="left").pack(fill="x", pady=(int(3 * s), 0))
        if not rows and not r.get("balances") and not r.get("error"):
            tk.Label(frame, text=r.get("note") or "暂无数据", bg=PANEL, fg=DIM,
                     font=f_body, anchor="w").pack(fill="x", pady=(int(3 * s), 0))

        tip.update_idletasks()
        tw, th = tip.winfo_width(), tip.winfo_height()
        wx, wy, _, _ = self._rect()
        cy = wy + self.gap // 2 + idx * (self.size + self.gap) + self.size // 2
        x = max(0, wx - tw - int(8 * s))
        y = max(0, min(cy - th // 2, self.root.winfo_screenheight() - th - 8))
        tip.geometry(f"+{x}+{y}")
        self.tip = tip

    # ---------------------------------------------------- 周期刷新
    def _tick(self) -> None:
        try:
            cfg = config.load()
            want = bool((cfg.get("widget") or {}).get("enabled"))
            if want != self.visible:
                if want:
                    self.root.deiconify()
                else:
                    self._hide_tip()
                    self.root.withdraw()
                self.visible = want
            sig = self._metrics()
            if sig != getattr(self, "_screen_sig", None):
                self._screen_sig = sig
                self._sig = None
                self.canvas.configure(width=self.width)
                self._place()
                self._dbg(f"display changed {sig} size={self.size}")
            if want:
                self._draw()
                self._to_bottom()
                if os.environ.get("QUOTA_WIDGET_TIP") and self.items:
                    if not getattr(self, "_tip_forced", False):
                        self._tip_forced = True
                        self.root.after(400, lambda: self._show_tip(self.items[0], 0))
                self._dbg(f"tick geo={self.root.geometry()} vis={self.root.winfo_ismapped()} "
                          f"items={self.items}")
        except Exception as e:
            self._dbg(f"tick error {type(e).__name__}: {e}")
        self.root.after(1500, self._tick)

    def _draw(self) -> None:
        from .scheduler import scheduler
        st = scheduler.state()["results"]
        cfg = config.load()
        enabled = cfg.get("enabled") or {}
        pref = [x for x in (cfg.get("order") or ORDER) if x in ORDER]
        order = pref + [x for x in ORDER if x not in pref]
        shown = [p for p in order if enabled.get(p, True) and p in st
                 and st[p].get("ok")
                 and (st[p].get("windows") or st[p].get("balances"))]
        if not shown:
            shown = []

        step = self.size + self.gap
        need_h = self.gap + len(shown) * step
        if need_h < 60:
            need_h = 60
        if abs(need_h - self.height) > 1:
            self.height = need_h
            self.canvas.configure(height=need_h)
            y = self.root.winfo_y()
            top, bottom = self._work()
            y = max(top, min(y, bottom - need_h))
            self.root.geometry(f"{self.width}x{self.height}+{self.root.winfo_x()}+{y}")
        self.items = shown
        sig = (round(self.scale, 2), tuple(
            (pid, tuple((w.get("label"), w.get("used"), w.get("reset_at")) for w in (st[pid].get("windows") or [])),
             bool(st[pid].get("error")))
            for pid in shown))
        if sig == getattr(self, "_sig", None):
            return
        self._sig = sig
        self.canvas.delete("all")
        s = self.scale

        for i, pid in enumerate(shown):
            r = st[pid]
            cy = self.gap // 2 + i * step + self.size // 2
            cx = self.width // 2
            hourly, weekly, monthly = _split(r)
            self.canvas.create_image(
                cx, cy, image=self._icon(pid, hourly, weekly, monthly, bool(r.get("error"))))

    def _icon(self, pid: str, hourly: dict | None, weekly: dict | None,
              monthly: dict | None, err: bool):
        key = (pid, round((hourly or {}).get("used") or -1), round((weekly or {}).get("used") or -1),
               round((monthly or {}).get("used") or -1), self.size, err)
        cached = self._icons.get(key)
        if cached is not None:
            return cached
        img = render_icon(self.size, pid, hourly, weekly, monthly, err)
        ph = ImageTk.PhotoImage(img)
        self._icons[key] = ph
        return ph
