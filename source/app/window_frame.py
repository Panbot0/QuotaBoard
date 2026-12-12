"""Keep Windows taskbar behaviour and DWM transitions on the borderless dashboard."""
import ctypes
from ctypes import wintypes

from .motion import _monitor

GWL_STYLE = -16
WS_CAPTION = 0x00C00000
WS_SYSMENU = 0x00080000
WS_THICKFRAME = 0x00040000
WS_MINIMIZEBOX = 0x00020000
WS_MAXIMIZEBOX = 0x00010000
WINDOW_STYLE = WS_CAPTION | WS_SYSMENU | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
WM_NCCALCSIZE = 0x0083
WM_NCDESTROY = 0x0082
WM_STYLECHANGING = 0x007C

_user = ctypes.windll.user32
_controls = ctypes.WinDLL("comctl32")
_message_args = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_proc = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, *_message_args, ctypes.c_size_t, ctypes.c_size_t)
_controls.DefSubclassProc.argtypes = _message_args
_controls.DefSubclassProc.restype = ctypes.c_ssize_t
_controls.SetWindowSubclass.argtypes = [wintypes.HWND, _proc, ctypes.c_size_t, ctypes.c_size_t]
_controls.RemoveWindowSubclass.argtypes = [wintypes.HWND, _proc, ctypes.c_size_t]


@_proc
def _frame_proc(hwnd, message, wp, lp, subclass_id, data):
    if message == WM_STYLECHANGING and ctypes.c_int(wp).value == GWL_STYLE and lp:
        # WinForms recomputes the style on opacity changes and on Show/Hide.
        styles = (wintypes.DWORD * 2).from_address(lp)
        styles[1] |= WINDOW_STYLE
    if message == WM_NCCALCSIZE and lp:
        # Both forms of WM_NCCALCSIZE start with the proposed client RECT.
        # The system maximized frame extends past the work area on all sides.
        if _user.IsZoomed(wintypes.HWND(hwnd)):
            _, monitor = _monitor(hwnd)
            if monitor:
                rect = wintypes.RECT.from_address(lp)
                work = monitor.work
                rect.left, rect.top = max(rect.left, work.left), max(rect.top, work.top)
                rect.right, rect.bottom = min(rect.right, work.right), min(rect.bottom, work.bottom)
        return 0
    if message == WM_NCDESTROY:
        _controls.RemoveWindowSubclass(hwnd, _frame_proc, subclass_id)
    return _controls.DefSubclassProc(hwnd, message, wp, lp)


def install_frame(hwnd):
    """Called on the WinForms UI thread before the first Show()."""
    handle = wintypes.HWND(hwnd)
    if not _controls.SetWindowSubclass(handle, _frame_proc, 1, 0):
        # Even without custom frame handling, keep taskbar minimization available.
        flags = WS_SYSMENU | WS_MINIMIZEBOX | WS_MAXIMIZEBOX
    else:
        flags = WINDOW_STYLE
    style = _user.GetWindowLongW(handle, GWL_STYLE)
    _user.SetWindowLongW(handle, GWL_STYLE, style | flags)
    # SWP_FRAMECHANGED without moving, resizing, activating or changing z-order.
    _user.SetWindowPos(handle, None, 0, 0, 0, 0, 0x0020 | 0x0017)


def restore_if_minimized(hwnd):
    handle = wintypes.HWND(hwnd)
    if _user.IsIconic(handle):
        _user.ShowWindow(handle, 9)  # SW_RESTORE preserves the previous maximized state.
