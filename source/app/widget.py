"""桌面挂件：贴桌面底层、吸附右侧、可上下拖动的双环用量图标。

外环 = 周期额度（周/月），内环 = 小时额度；剩余低于 25% 变橙色。
"""
from __future__ import annotations

import ctypes
import math
import os
import pathlib
import threading
import time
import tkinter as tk
from pathlib import Path

import requests
from PIL import Image, ImageChops, ImageDraw, ImageFont, ImageTk

from . import accounts, config, i18n, runtime
from .motion import display_period, primary_display

KEY_BG = "#010203"
GREEN = "#63c08c"
ORANGE = "#e0913c"
RED = "#e5534b"
TRACK = "#1d1e21"
CORE_ALPHA = 0.50                            # 内圈月额度圆盘的透明度
TEXT = "#e6e8ec"
DIM = "#8b929e"
PANEL = "#15171c"
ZOOM = 1.58

# Panel, text, secondary text, track, outer ring, inner ring, warning, border.
THEMES = {
    "classic": (PANEL, TEXT, DIM, TRACK, GREEN, GREEN, ORANGE, "#2a2e36"),
    "porcelain": ("#eef1fa", "#222d47", "#4d5d79", "#c4cde0", "#008474", "#3567c3", "#bd5106", "#ffffff"),
    "flight": ("#181e24", "#f2f5f8", "#b5c2ce", "#40484e", "#b3ee88", "#6de3f6", "#ff873e", "#73808b"),
}

DOMAINS = {
    "codex": "openai.com",
    "grok": "x.ai",
    "gemini": "gemini.google.com",
    "deepseek": "deepseek.com",
    "volc": "volcengine.com",
    "aliyun": "aliyun.com",
}

# 视觉配平：同样塞进方框时，描边圆环(Grok)与实心块(DeepSeek)看起来更重，按比例缩一点
LOGO_SCALE = {"codex": 1.00, "grok": 1.75, "gemini": 0.86,
              "deepseek": 0.84, "volc": 0.92, "aliyun": 1.15}

HWND_BOTTOM = 1
GW_HWNDPREV = 3
SWP_NOSIZE, SWP_NOMOVE, SWP_NOACTIVATE = 0x0001, 0x0002, 0x0010
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00000080, 0x08000000

class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _RECT(ctypes.Structure):
    _fields_ = [("l", ctypes.c_long), ("t", ctypes.c_long),
                ("r", ctypes.c_long), ("b", ctypes.c_long)]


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


def logo_image(pid: str, px: int, theme="classic") -> Image.Image | None:
    folder = config.DATA / "logos"
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / f"{pid}.png"
    assets = pathlib.Path(__file__).resolve().parent / "assets"
    local = assets / f"{pid}.png"
    if not local.exists():
        local = assets / "providers" / f"{pid}.png"
    if pid == "codex":
        cache = assets / "providers" / "codex-widget.png"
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
        key = (pid, px, theme)
        if key in _logo_memo:
            return _logo_memo[key]
        original = assets / "providers" / f"{pid}.png"
        colored = theme != "classic" and pid not in ("codex", "grok") and original.exists()
        im = Image.open(original if colored else cache).convert("RGBA")
        if theme == "porcelain" and not colored:
            ink = Image.new("RGBA", im.size, THEMES[theme][1])
            ink.putalpha(im.getchannel("A"))
            im = ink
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


def _rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _mix(fg: str, bg: str, a: float) -> tuple[int, int, int]:
    """把 fg 以透明度 a 叠在 bg 上的等效颜色（Tk 画布不支持真 alpha，先算好）。"""
    f, b = _rgb(fg), _rgb(bg)
    return tuple(round(f[i] * a + b[i] * (1 - a)) for i in range(3))


def _widget_font(px: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    name = "segoeuib.ttf" if bold else "segoeui.ttf"
    path = Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / name
    try:
        return ImageFont.truetype(str(path), px)
    except OSError:
        return ImageFont.load_default()


def _balance_text(balance: dict) -> str:
    raw = str(balance.get("amount") or "0")
    try:
        value = float(raw)
        amount = f"{value:.4f}".rstrip("0").rstrip(".")
    except (TypeError, ValueError):
        amount = raw
    return amount


def render_balance_card(size: int, balance: dict, err: bool = False, theme="classic") -> Image.Image:
    """DeepSeek 按量余额卡片，与轮盘占用相同的方形区域。"""
    SS = 4
    S = size * SS
    c = S / 2.0
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    panel, ink, *_, edge = THEMES[theme]
    d.rounded_rectangle((SS, SS, S - SS - 1, S - SS - 1), radius=round(S*.28) if theme=="porcelain" else 8*SS,
                        fill=panel, outline="#30343d" if theme=="classic" else edge, width=SS)
    logo = logo_image("deepseek", max(1, round(S * (.27 if theme=="classic" else .37))), theme)
    if logo:
        im.alpha_composite(logo, (int(c - logo.width / 2), round(S * .06)))
    amount = _balance_text(balance)
    font_size = max(1, round(S * .32))
    amount_font = _widget_font(font_size, True)
    width = d.textlength(amount, font=amount_font)
    if width > S - 2 * SS:
        amount_font = _widget_font(max(1, int(font_size * (S - 2*SS) / width)), True)
    d.text((c, round(S * .65)), amount, font=amount_font, fill=ink, anchor="mm")
    if err:
        r = size * 0.10 * SS
        d.ellipse((S - 2 * r, S - 2 * r, S, S), fill="#e5645c")
    return im.resize((size, size), Image.LANCZOS)


def render_icon(size: int, pid: str, hourly: dict | None, weekly: dict | None,
                monthly: dict | None = None, err: bool = False,
                balance: dict | None = None, theme="classic") -> Image.Image:
    """整枚图标（双环 + logo）先用 4 倍尺寸画，再 LANCZOS 缩回，边缘才平滑。"""
    if pid == "deepseek" and balance is not None and not (hourly or weekly or monthly):
        return render_balance_card(size, balance, err, theme)
    SS = 4
    S = size * SS
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    c = S / 2.0

    panel, _, _, track, outer, short, warning, edge = THEMES[theme]
    if theme != "classic":
        light = theme == "porcelain"
        d.ellipse((2, 2, S-3, S-3), fill=panel, outline=edge, width=max(1, S//50))
        for n in range(12):
            radius = S * (.26 - n*.007)
            color = _mix("#a6b5cf" if light else "#040709", panel, (12-n)/22)
            d.ellipse((c-radius,c-radius,c+radius,c+radius), fill=color)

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
        if theme == "porcelain" and not item:
            return
        d.ellipse(box, outline=track, width=wid)
        if not item:
            return
        rem = 100 - (item.get("used") or 0)

        if theme != "classic":
            color = RED if dead else warning if rem <= 25 else short if inner else outer
            if dead and not inner:
                d.ellipse(box, outline=RED, width=wid)
            elif rem <= .4:
                d.ellipse((c-wid/2,c-rad,c+wid/2,c-rad+wid), fill=color)
            elif theme == "flight":
                for start in range(0, 360, 12):
                    d.arc(box, start-90, start-81, fill=color if start < rem*3.6 else track, width=wid)
                    d.arc(box, start-81, start-78, fill=panel, width=wid)
            else:
                d.arc(box, -90, -90+rem*3.6, fill=color, width=wid)
                for angle in (0, math.radians(rem*3.6)):
                    x = c + (rad-wid/2)*math.sin(angle)
                    y = c - (rad-wid/2)*math.cos(angle)
                    d.ellipse((x-wid/2,y-wid/2,x+wid/2,y+wid/2), fill=color)
            return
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
        col = warning if rem <= 25 else outer
        layer = Image.new("RGBA", (S, S), _rgb(col) + (0,))
        layer.putalpha(shape.point(lambda v: int(v * CORE_ALPHA)))
        im.alpha_composite(layer)

    ring(21.5 / 46, 3.6 / 46, weekly, False)
    ring(15 / 46, 3.0 / 46, hourly, True)
    liquid(monthly)
    logo = logo_image(pid, max(1, int(size * 0.37 * SS * LOGO_SCALE.get(pid, 1.0))), theme)
    if logo:
        im.alpha_composite(logo, (int(c - logo.width / 2), int(c - logo.height / 2)))
    if err:
        r = size * 0.10 * SS
        d.ellipse((S - 2 * r, S - 2 * r, S, S), fill="#e5645c")
    return im.resize((size, size), Image.LANCZOS)


def _magnify(count, focus, size, room):
    if focus is None:
        return [0.] * count
    extra = [size * (ZOOM - 1) * math.exp(-2.15 * (i - focus) ** 2) for i in range(count)]
    factor = min(1., max(0, room) / sum(extra))
    return [v * factor for v in extra]


def _dock_layout(size, gap, inset, height, growth):
    """平分新增高度，碰到工作区边缘时把余量让给另一端。"""
    total = sum(growth)
    step = size + gap
    y = max(0, min(inset + gap // 2 - total / 2,
                   height - len(growth) * step + gap - total))
    for extra in growth:
        yield round(y), round(size + extra)
        y += step + extra


class DesktopWidget(threading.Thread):
    def __init__(self) -> None:
        super().__init__(daemon=True, name="desktop-widget")
        self.root: tk.Tk | None = None
        self.canvas: tk.Canvas | None = None
        self.scale = 1.0
        self.items: list[str] = []          # 当前显示的 provider id
        self._sprites = {}
        self._growth = []
        self._hover = self._focus = None
        self._last_frame = time.perf_counter()
        self._deadline = 0.
        self._precise = False
        self._moving = self._tip_moving = False
        self._inset = 0
        self._tip_box = None
        self._tip_canvas = None
        self.tip: tk.Toplevel | None = None
        self._tip_fade_job: str | None = None
        self._tip_alpha = 0.0
        self._tip_hiding = False
        self.drag: dict | None = None
        self._btn_down = False
        self.visible = False
        self._alpha = 0.0
        self._fade_job: str | None = None
        self.size = 64
        self.gap = 10
        self.width = 84
        self.height = 200

    def _metrics(self) -> tuple:
        """按本机 DPI、分辨率、刷新率算尺寸与轮询节奏。"""
        self.period = display_period()
        sw, sh, dpi, self._area = primary_display()
        scale = max(1.0, dpi / 96.0)
        # 以 2160 高为基准：本机取 1.0 不变，1080p 缩到 0.9，更高分辨率最多放大 10%
        res = max(0.90, min(1.10, (min(sw, sh) / 2160.0) ** 0.20))
        self.idle_ms = 100
        self._display_scale = scale * res
        self._fit_icons(len(self.items))
        return sw, sh, dpi, self._area

    def _fit_icons(self, count):
        # Reserve space for one magnified icon and the neighbouring rings.
        available = self._area[3] - self._area[1]
        self.scale = min(self._display_scale, available / (53 * (count + 1)))
        self.size = max(1, int(46 * self.scale))
        self.gap = max(0, int(7 * self.scale))
        self._margin = max(0, (int(56 * self.scale) + 1) // 2 - (self.size + 1) // 2)
        self.width = math.ceil(self.size * ZOOM) + self._margin * 2

    def _work(self) -> tuple[int, int]:
        """工作区上下边界，扣掉任务栏。"""
        return self._area[1], self._area[3]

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
            self.root.attributes("-alpha", 0.0)
        except Exception:
            pass
        self.root.withdraw()
        self._screen_sig = self._metrics()

        self.canvas = tk.Canvas(self.root, bg=KEY_BG, highlightthickness=0,
                                width=self.width, height=int(180 * self.scale))
        self.canvas.pack()
        self._start_poll()

        self._place()
        self._dbg(f"place {self.root.geometry()} hwnd={self._hwnd()}")
        runtime.ON_WIDGET_CHANGE[0] = self.nudge
        self.root.after(200, self._tick)
        try:
            self.root.mainloop()
        finally:
            self._timer_precision(False)

    def nudge(self) -> None:
        """设置开关变更时立即唤醒挂件刷新，无需等待下一次 1.5s 轮询。"""
        root = self.root
        if not root:
            return
        try:
            root.after(0, self._tick_once)
        except Exception:
            pass

    def hide_instant(self) -> None:
        """退出进程前从任意线程立即通过 Win32 隐藏桌面挂件与浮窗，无需等 Tk 主循环。"""
        if os.name != "nt":
            return
        u = ctypes.windll.user32
        for w in (self.tip, self.root):
            if not w:
                continue
            try:
                hwnd = int(w.wm_frame(), 16)
                if hwnd:
                    u.ShowWindow(ctypes.c_void_p(hwnd), 0)
            except Exception:
                pass

    # ---------------------------------------------------- 窗口位置
    def _place(self) -> None:
        cfg = config.load()
        y = (cfg.get("widget") or {}).get("y")
        top, bottom = self._work()
        x = self._area[2] - self.width - int(6 * self.scale)
        if os.environ.get("QUOTA_WIDGET_X"):
            x = int(os.environ["QUOTA_WIDGET_X"])
        if y is None:
            y = max(top + 40, (top + bottom - int(180 * self.scale)) // 2)
        self._position(x, int(y))

    def _position(self, x, y):
        top, bottom = self._work()
        # 保存的 y 始终指向收起的轮盘，透明扩展区不计入拖动坐标。
        base = max(60, self.gap + len(self.items) * (self.size + self.gap))
        self.height = min(bottom - top, base + self.size)
        y = max(top, min(y, bottom - base))
        origin = max(top, min(y - self.size // 2, bottom - self.height))
        self._inset = y - origin
        self.canvas.configure(width=self.width, height=self.height)
        self.root.geometry(f"{self.width}x{self.height}+{x}+{origin}")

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
        insert_after = target if target and target != hwnd else HWND_BOTTOM
        u.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0,
                       SWP_NOSIZE | SWP_NOMOVE | SWP_NOACTIVATE)

    # ---------------------------------------------------- 鼠标（轮询）
    def _start_poll(self) -> None:
        """用 Tk 轮询避免低层钩子重入，动画期间按屏幕刷新率调度。"""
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

    def _timer_precision(self, active):
        if active == self._precise:
            return
        if active:
            self._precise = ctypes.windll.winmm.timeBeginPeriod(1) == 0
        else:
            ctypes.windll.winmm.timeEndPeriod(1)
            self._precise = False

    def _poll(self) -> None:
        started = time.perf_counter()
        pt = _POINT()
        try:
            u = ctypes.windll.user32
            btn = bool(u.GetAsyncKeyState(0x01) & 0x8000)
            u.GetCursorPos(ctypes.byref(pt))
            idx = self._hit(pt.x, pt.y)
            if btn and not self._btn_down:
                self._btn_down = True
                if idx is not None:
                    self._dbg(f"START pt=({pt.x},{pt.y}) rect={self._rect()} idx={idx}")
                    self.drag = {"screen_y": pt.y, "win_y": self._rect()[1] + self._inset,
                                 "moved": False, "idx": idx}
                    self._set_hover(None)
            elif not btn and self._btn_down:
                self._btn_down = False
                if self.drag:
                    self._finish_drag()
            elif btn and self.drag:
                self._drag_to(pt.y)
            elif not btn:
                self._set_hover(idx)
            self._animate()
        except Exception as e:
            self._dbg(f"poll error {type(e).__name__}")
        active = bool(self.drag or self._tip_fade_job or self._fade_job or
                      (self.visible and (self._moving or self._tip_moving)))
        self._timer_precision(active)
        if active:
            # Keep deadlines independent of the time spent painting this frame.
            now = time.perf_counter()
            self._deadline = (self._deadline or started) + self.period
            if self._deadline <= now:
                self._deadline = now + .001
            delay = max(1, round((self._deadline - now) * 1000))
        else:
            self._deadline = 0.
            delay = 12 if self.visible and self._near(pt.x, pt.y) else self.idle_ms
        self.root.after(delay, self._poll)

    def _hit(self, x: int, y: int) -> int | None:
        self._focus = None
        if not self.visible or not self.items:
            return None
        wx, wy, ww, _ = self._rect()
        # 两个图标之间的放大比例略小，保持悬停区域稳定，避免反复淡出。
        left = wx if self._hover is not None else wx + ww - self.size - 2*self._margin
        if not left <= x <= wx + ww:
            return None
        rel = y - wy
        first, last = self._bounds[0], self._bounds[-1]
        if not first[0] <= rel < last[0] + last[1]:
            return None
        # 透明间隙允许连续滑动，但不能穿过前台应用触发刷新。
        u = ctypes.windll.user32
        hit = u.WindowFromPoint(_POINT(x, y))
        if hit and u.GetAncestor(hit, 2) != self._hwnd():
            name = ctypes.create_unicode_buffer(128)
            u.GetClassNameW(hit, name, len(name))
            if name.value not in {"WorkerW", "Progman", "SHELLDLL_DefView", "SysListView32"}:
                return None
        # 用整列中心做基准，贴近工作区上下边缘时也能跟随整体位移。
        mid = (first[0] + last[0] + last[1]) / 2
        pos = (rel - mid) / (self.size + self.gap) + (len(self.items) - 1) / 2
        self._focus = max(0., min(len(self.items) - 1, pos))
        if self._hover is not None and abs(self._hover - self._focus) < .55:
            return self._hover
        return round(self._focus)

    def _drag_to(self, y: int) -> None:
        dy = y - self.drag["screen_y"]
        if abs(dy) > 2:
            self.drag["moved"] = True
        if self.drag["moved"]:
            self._position(self._rect()[0], self.drag["win_y"] + dy)
            self._paint()

    def _finish_drag(self) -> None:
        d = self.drag
        self._dbg(f"FINISH moved={d and d.get('moved')} y={self._rect()[1]}")
        self.drag = None
        if not d:
            return
        if d["moved"]:
            y = self._rect()[1] + self._inset
            config.update(lambda cfg: cfg["widget"].update(y=y))
            return
        idx = d["idx"]
        if idx is not None and idx < len(self.items):
            from .scheduler import scheduler
            scheduler.refresh(accounts.account_id(self.items[idx]))

    def _set_hover(self, idx: int | None) -> None:
        if idx == self._hover:
            return
        self._hover = idx
        if idx is None:
            self._hide_tip()
        elif idx < len(self.items):
            self._show_tip(self.items[idx], idx)

    def _animate(self):
        now = time.perf_counter()
        dt = min(.032, now - self._last_frame)
        self._moving = self._tip_moving = False
        self._last_frame = now
        if not self.visible:
            return
        k = 1 - math.exp(-dt / .047)
        if self._hover is not None or any(self._growth):
            room = self.height - len(self.items) * (self.size + self.gap)
            target = _magnify(len(self.items), self._focus if self._hover is not None else None,
                              self.size, room)
            if target != self._growth:
                self._moving = True
                self._growth = [b if abs(a-b) < .25 else a + (b-a)*k
                                for a, b in zip(self._growth, target)]
                self._paint()
        if self.tip and not self._tip_hiding:
            self._move_tip(k)

    def _fade_to(self, target, duration_ms=220, on_done=None):
        self._fade(self.root, target, duration_ms, on_done)

    def _fade_tip(self, target, duration_ms, on_done=None):
        self._fade(self.tip, target, duration_ms, on_done)

    def _fade(self, window, target, duration_ms, on_done):
        self._timer_precision(True)
        is_tip = window is self.tip
        job = "_tip_fade_job" if is_tip else "_fade_job"
        alpha = "_tip_alpha" if is_tip else "_alpha"
        if pending := getattr(self, job):
            self.root.after_cancel(pending)
        start = getattr(self, alpha)
        delta = target - start
        begin = time.perf_counter()

        def step():
            t = min(1., (time.perf_counter() - begin) * 1000 / duration_ms)
            eased = 1 - (1-t)**3 if delta > 0 else t*t*(3-2*t)
            value = target if t == 1 else start + delta * eased
            setattr(self, alpha, value)
            window.attributes("-alpha", value)
            if t < 1:
                setattr(self, job, self.root.after(max(1, round(self.period * 1000)), step))
            else:
                setattr(self, job, None)
                if on_done:
                    on_done()

        step()

    def _destroy_tip_now(self) -> None:
        if self._tip_fade_job is not None and self.root:
            try:
                self.root.after_cancel(self._tip_fade_job)
            except Exception:
                pass
            self._tip_fade_job = None
        if self.tip:
            try:
                self.tip.destroy()
            except Exception:
                pass
            self.tip = self._tip_box = self._tip_canvas = None
            self._tip_labels = []
            self._tip_alpha = 0.0
            self._tip_hiding = False

    def _hide_tip(self, immediate: bool = False) -> None:
        if immediate:
            self._hover = self._focus = None
            self._destroy_tip_now()
            return
        if not self.tip or self._tip_hiding:
            return
        self._tip_hiding = True
        self._fade_tip(0.0, 130, on_done=self._destroy_tip_now)

    def _show_tip(self, pid: str, idx: int) -> None:
        aid = accounts.account_id(pid)
        r = self._results.get(pid)
        if not r:
            return
        cfg = self._cfg
        lang = i18n.norm_lang(cfg.get("language"))
        row = next((row for row in accounts.ordered(cfg) if row["id"] == aid), None)
        if row is None:
            self._hide_tip()
            return
        theme = self._theme
        panel, ink, dim, track, outer, short, warning, edge = THEMES[theme]
        styled = theme != "classic"
        signature = (pid, accounts.display_name(row), r, lang, theme)
        if self.tip and self._tip_sig == signature:
            if self._tip_hiding:
                self._tip_hiding = False
                self._fade_tip(.96, 100)
            return
        s = self._display_scale
        first = self.tip is None
        if first:
            self.tip = tk.Toplevel(self.root)
            self.tip.overrideredirect(True)
            self.tip.configure(bg=KEY_BG)
            self.tip.attributes("-alpha", 0.)
            self.tip.attributes("-transparentcolor", KEY_BG)
            self.tip.attributes("-topmost", True)
            wx, wy, _, wh = self._rect()
            top, bottom = self._work()
            top, bottom = max(top, wy - round(200*s)), min(bottom, wy + wh + round(200*s))
            right = max(1, wx - int(8*s))
            self._tip_width = min(right, round(400*s))
            self._tip_top = top
            self._tip_height = bottom - top
            self.tip.geometry(f"{self._tip_width}x{self._tip_height}+{right-self._tip_width}+{top}")
            canvas = self._tip_canvas = tk.Canvas(self.tip, bg=KEY_BG, highlightthickness=0)
            canvas.pack(fill="both", expand=True)
            self._panel = canvas.create_polygon(0, 0, 0, 0, 0, 0, smooth=True, fill=panel, outline=edge)
            self._tip_labels = []
        direction = idx - getattr(self, "_tip_index", idx)
        self._tip_index = idx
        self._tip_sig = signature
        lines = []
        head = i18n.tr_provider(r.get("provider", ""), r.get("name", pid), lang)
        if username := accounts.display_name(row):
            head += f"  ·  {username}"
        if r.get("plan"):
            head += f"  ·  {i18n.tr_text(r['plan'], lang)}"
        lines.append((head, ink, 0))
        bars = {}
        hourly = _split(r)[0]
        gap = round((8 if styled else 3)*s)
        # 悬停窗列出该家全部窗口（按后端顺序，最多 4 条），不只取内/外环那两条
        for w in (r.get("windows") or [])[:4]:
            rem = 100 - (w.get("used") or 0)
            hint = i18n.fmt_left_short(w.get("reset_at"), lang) or i18n.tr_text(w.get("note") or "", lang)
            rem_text = f"{rem:.0f}% left" if lang == "en" else f"剩余 {rem:.0f}%"
            label = i18n.tr_text(str(w.get("label") or "额度"), lang)
            detail = rem_text + (f"  {hint}" if hint else "")
            if styled:
                color = RED if rem <= .4 else warning if rem <= 25 else short if w is hourly else outer
                bars[len(lines)] = (max(0, min(1, rem/100)), color)
                lines.append((f"{rem_text}   {label}   {hint}", ink if theme=="porcelain" else color, gap))
            else:
                lines.extend([(label, dim, gap), (detail, ink, 0)])
        for b in r.get("balances") or []:
            blabel = i18n.tr_text(b["label"], lang)
            lines.append((f"{blabel}  {b['amount']} {b['currency']}", ink, gap))
        if r.get("error"):
            lines.append((i18n.tr_text(r["error"], lang)[:160], "#e5645c", gap))
        if len(lines) == 1:
            lines.append((i18n.tr_text(r.get("note") or "暂无数据", lang), ink, gap))

        # Keep a single transparent surface stationary. Tk paints the entire
        # moving panel in its canvas back buffer, including text and border.
        canvas = self._tip_canvas
        px, py = (round(15*s), round(12*s)) if styled else (round(8*s), round(6*s))
        self._tip_pad = px
        canvas.delete("meter")
        self._meters = []
        width, height = 0, py
        for i, (text, color, spacing) in enumerate(lines):
            if i >= len(self._tip_labels):
                # Negative Tk font sizes are pixels: apply Windows DPI only once.
                font = ("Microsoft YaHei UI", -round((14 if i == 0 else 13)*s),
                        "bold" if i == 0 else "normal")
                if theme == "flight" and i:
                    font = ("Consolas", -round(14*s), "bold")
                node = canvas.create_text(0, 0, anchor="nw", font=font,
                                          width=max(1, self._tip_width - 2*px - 4))
                self._tip_labels.append(None)
            else:
                node = self._tip_labels[i][0]
            canvas.itemconfigure(node, text=text, fill=color, state="normal")
            l, t, rgt, btm = canvas.bbox(node)
            width = max(width, rgt-l)
            height += spacing
            self._tip_labels[i] = (node, color, height)
            height += btm-t
            if i in bars:
                fraction, color = bars[i]
                style = dict(tags="meter", width=max(1, round(5*s)), capstyle="round")
                if theme == "flight":
                    style.update(dash=(max(1,round(4*s)), max(1,round(2*s))), capstyle="butt")
                rail = canvas.create_line(0,0,1,0, fill=track, **style)
                fill = canvas.create_line(0,0,1,0, fill=color, state="normal" if fraction else "hidden", **style)
                self._meters.append((rail, fill, height+round(6*s), fraction))
                height += round(12*s)
                width = max(width, min(round(220*s), self._tip_width-2*px-4))
        for node, _, _ in self._tip_labels[len(lines):]:
            canvas.itemconfigure(node, state="hidden")
        self._line_count = len(lines)
        self._tip_size = width + 2*px + 2, height + py + 2
        self._tip_slide = int(math.copysign(5*s, direction)) if not first and direction else 0
        if first:
            self._clip_bottom = canvas.create_rectangle(0, 0, 0, 0, fill=KEY_BG, outline="")
        canvas.tag_raise(self._clip_bottom)
        self._tip_start = time.perf_counter()
        self._tip_dirty = True
        self._move_tip(0.)
        if first or self._tip_hiding:
            self._tip_hiding = False
            self._fade_tip(.96, 140)

    def _move_tip(self, k):
        _, wy, _, _ = self._rect()
        y, size = self._bounds[self._tip_index]
        tw, th = self._tip_size
        cy = max(th/2, min(wy - self._tip_top + y + size/2, self._tip_height - th/2))
        target = (tw, th, cy)
        if self._tip_box == target and not self._tip_slide and not self._tip_dirty:
            return
        self._tip_dirty = False
        self._tip_moving = True
        self._tip_box = tuple(b if abs(a-b) < .5 else a + (b-a)*k
                              for a, b in zip(self._tip_box or target, target))
        w, h, center = self._tip_box
        x, top = self._tip_width - round(w), round(center - h/2)
        bottom = round(center + h/2)
        canvas = self._tip_canvas
        right, low = self._tip_width-1, bottom-1
        radius = min(w/2, h/2, {"classic":0, "porcelain":21, "flight":8}[self._theme]*self._display_scale)
        canvas.coords(self._panel, x+radius,top, right-radius,top, right,top, right,top+radius,
                      right,low-radius, right,low, right-radius,low, x+radius,low,
                      x,low, x,low-radius, x,top+radius, x,top)
        canvas.coords(self._clip_bottom, x, bottom, self._tip_width, max(bottom, top + th))
        t = min(1., (time.perf_counter() - self._tip_start)/.13) if self._tip_slide else 1.
        offset = round(self._tip_slide * (1-t)**3)
        left, end = x+self._tip_pad, right-self._tip_pad
        for rail, fill, dy, fraction in self._meters:
            y = top + dy + offset
            canvas.coords(rail, left,y,end,y)
            canvas.coords(fill, left,y,left+(end-left)*fraction,y)
        for node, color, dy in self._tip_labels[:self._line_count]:
            canvas.coords(node, left, top + dy + offset)
            if self._tip_slide:
                canvas.itemconfigure(node, fill="#%02x%02x%02x" % _mix(color, THEMES[self._theme][0], 1-.45*(1-t)**2))
        if t == 1:
            self._tip_slide = 0

    # ---------------------------------------------------- 周期刷新
    def _tick_once(self) -> None:
        try:
            cfg = config.load()
            want = bool((cfg.get("widget") or {}).get("enabled"))
            sig = self._metrics()
            if sig != getattr(self, "_screen_sig", None):
                self._screen_sig = sig
                self._sig = None
                self._dbg(f"display changed {sig} size={self.size}")
            if want:
                self._draw(cfg)
                if self.items:
                    if not self.visible:
                        self.visible = True
                        self._alpha = 0.0
                        try:
                            self.root.attributes("-alpha", 0.0)
                        except Exception:
                            pass
                        self.root.deiconify()
                        self._to_bottom()
                        self._fade_to(1.0, 200)
                    elif self._hover is None and not self.drag:
                        self._to_bottom()
                elif self.visible:
                    self.visible = False
                    self._hide_tip(immediate=True)
                    self._fade_to(0.0, 160, on_done=self.root.withdraw)
                if os.environ.get("QUOTA_WIDGET_TIP") and self.items:
                    if not getattr(self, "_tip_forced", False):
                        self._tip_forced = True
                        self.root.after(400, lambda: self._show_tip(self.items[0], 0))
                self._dbg(f"tick geo={self.root.geometry()} vis={self.root.winfo_ismapped()} "
                          f"count={len(self.items)}")
            elif self.visible:
                self.visible = False
                self._hide_tip(immediate=True)
                self._fade_to(0.0, 160, on_done=self.root.withdraw)
        except Exception as e:
            self._dbg(f"tick error {type(e).__name__}")

    def _tick(self) -> None:
        self._tick_once()
        self.root.after(1500, self._tick)

    def _draw(self, cfg) -> None:
        from .scheduler import scheduler
        enabled = {row["id"] for row in accounts.ordered(cfg) if row.get("enabled", True)}
        cards = accounts.ordered_cards(cfg, scheduler.state()["results"])
        st = {card["id"]: card["result"] for card in cards if card["account_id"] in enabled and card["result"]}
        self._cfg, self._results = cfg, st
        shown = [cid for cid, result in st.items() if result.get("ok")
                 and (result.get("windows") or result.get("balances"))]

        if shown != self.items or getattr(self, "_sig", None) is None:
            self._hide_tip(immediate=True)
            self._hover = self._focus = self.drag = None
            self.items = shown
            self._fit_icons(len(shown))
            self._growth = [0.] * len(shown)
            self._place()
        theme = cfg["widget"].get("theme", "classic")
        if theme not in THEMES:
            theme = "classic"
        if getattr(self, "_theme", None) != theme:
            self._destroy_tip_now()
            self._theme = theme
        sig = (self.size, theme, tuple(
            (pid, st[pid]["provider"], st[pid].get("plan"), st[pid].get("windows"),
             st[pid].get("balances"), bool(st[pid].get("error"))) for pid in shown))
        if sig != getattr(self, "_sig", None):
            sprites = {}
            for pid in shown:
                r = st[pid]
                balance = ((r.get("balances") or [None])[0]
                           if r.get("provider") == "deepseek" and r.get("plan") == "按量付费"
                           else None)
                args = (r["provider"], *_split(r), bool(r.get("error")), balance, theme)
                key = (self.size, args)
                old = self._sprites.get(pid)
                if old and old[0] == key:
                    sprites[pid] = old
                    continue
                base = render_icon(self.size, *args)
                large = render_icon(math.ceil(self.size * ZOOM), *args)
                node = old[1] if old else self.canvas.create_image(0, 0, anchor="ne")
                sprites[pid] = (key, node, large, {self.size: ImageTk.PhotoImage(base)})
            for pid in self._sprites.keys() - sprites.keys():
                self.canvas.delete(self._sprites[pid][1])
            self._sprites = sprites
            self._paint(force=True)
            self._sig = sig
        if self._hover is not None:
            self._show_tip(self.items[self._hover], self._hover)

    def _paint(self, force=False):
        previous = getattr(self, "_bounds", ())
        self._bounds = list(_dock_layout(self.size, self.gap, self._inset,
                                         self.height, self._growth))
        for i, (_, node, image, cache) in enumerate(self._sprites.values()):
            y, size = self._bounds[i]
            if not force and i < len(previous) and previous[i] == (y, size):
                continue
            if size not in cache:
                cache[size] = ImageTk.PhotoImage(image.resize((size, size), Image.LANCZOS))
            self.canvas.coords(node, self.width - self._margin, y)
            self.canvas.itemconfigure(node, image=cache[size])
