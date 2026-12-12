"""Native animation timing shared by the dashboard and the desktop widget."""
import ctypes
import os
from ctypes import wintypes


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("screen", wintypes.RECT),
                ("work", wintypes.RECT), ("flags", wintypes.DWORD),
                ("device", wintypes.WCHAR * 32)]


def _monitor(hwnd):
    user = ctypes.windll.user32
    user.MonitorFromWindow.restype = wintypes.HANDLE
    handle = user.MonitorFromWindow(wintypes.HWND(hwnd), 2 if hwnd else 1)
    info = _MonitorInfo()
    info.size = ctypes.sizeof(info)
    if not handle or not user.GetMonitorInfoW(wintypes.HANDLE(handle), ctypes.byref(info)):
        return None, None
    return wintypes.HANDLE(handle), info


def primary_display():
    """Primary screen and work area in physical pixels, plus effective DPI."""
    user = ctypes.windll.user32
    handle, info = _monitor(0)
    dpi = user.GetDpiForSystem() or 96
    if info:
        x, y = wintypes.UINT(), wintypes.UINT()
        if ctypes.windll.shcore.GetDpiForMonitor(handle, 0, ctypes.byref(x), ctypes.byref(y)) == 0:
            dpi = x.value or dpi
        area = info.work
        return (info.screen.right, info.screen.bottom, dpi,
                (area.left, area.top, area.right, area.bottom))
    w, h = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    return w, h, dpi, (0, 0, w, h)


def frame_period(hz: int) -> float:
    return 1 / (hz if 1 < hz <= 1000 else 60)


def display_period(hwnd=0) -> float:
    if os.name != "nt":
        return frame_period(60)
    user = ctypes.windll.user32
    gdi = ctypes.windll.gdi32
    if hwnd:
        _, info = _monitor(hwnd)
        if info and not info.flags & 1:
            gdi.CreateDCW.restype = wintypes.HDC
            dc = gdi.CreateDCW("DISPLAY", info.device, None, None)
            if dc:
                try:
                    return frame_period(gdi.GetDeviceCaps(wintypes.HDC(dc), 116))
                finally:
                    gdi.DeleteDC(wintypes.HDC(dc))
    user.GetDC.restype = wintypes.HDC
    dc = user.GetDC(None)
    try:
        return frame_period(gdi.GetDeviceCaps(wintypes.HDC(dc), 116))
    finally:
        user.ReleaseDC(None, wintypes.HDC(dc))
