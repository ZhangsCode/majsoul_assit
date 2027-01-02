"""Request activation, with a bounded recovery for a hidden foreground owner."""

import ctypes
import time
from ctypes import wintypes

import psutil
import win32api
import win32con
import win32gui
from PyQt5.QtWidgets import QApplication

from .capture import is_game_window, unobstructed
from .pointer import TOGGLE, held, press

_show_async = ctypes.WinDLL("user32").ShowWindowAsync
_show_async.argtypes = (wintypes.HWND, ctypes.c_int)
_show_async.restype = wintypes.BOOL
_BLOCKING_KEYS = (
    TOGGLE,
    win32con.VK_LBUTTON,
    win32con.VK_RBUTTON,
    win32con.VK_MBUTTON,
    win32con.VK_SHIFT,
    win32con.VK_CONTROL,
    win32con.VK_MENU,
    win32con.VK_LWIN,
    win32con.VK_RWIN,
)


def _client(hwnd):
    try:
        return (
            win32gui.GetClassName(hwnd) == "UnityWndClass"
            and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
            and win32gui.IsWindowEnabled(hwnd)
            and is_game_window(hwnd)
        )
    except (win32gui.error, psutil.Error, OSError):
        return False


def _caption(hwnd, front):
    """Require a real, visible game title bar with no intervening surface."""
    if (
        not front
        or front == hwnd
        or win32gui.GetForegroundWindow() != front
        or not win32gui.IsWindow(front)
        or win32gui.IsWindowVisible(front)
        or not _client(hwnd)
        or win32gui.IsIconic(hwnd)
        or held(_BLOCKING_KEYS)
    ):
        return None
    x, y = win32gui.ClientToScreen(hwnd, (0, 0))
    _, _, w, h = win32gui.GetClientRect(hwnd)
    top = win32gui.GetWindowRect(hwnd)[1]
    if not (w >= 640 and h >= 350 and 16 <= y - top <= 100):
        return None
    pt = x + w // 2, (top + y) // 2
    if not all(-32768 <= n <= 32767 for n in pt):
        return None
    if not unobstructed((hwnd, x, y, w, h)) or win32gui.WindowFromPoint(pt) != hwnd:
        return None
    packed = (pt[0] & 65535) | ((pt[1] & 65535) << 16)
    ok, hit = win32gui.SendMessageTimeout(
        hwnd,
        win32con.WM_NCHITTEST,
        0,
        ctypes.c_int32(packed).value,
        win32con.SMTO_ABORTIFHUNG,
        60,
    )
    return pt if ok and hit == win32con.HTCAPTION else None


def _activate_caption(hwnd, front):
    """Only when a hidden window owns focus. Never press in a client area."""
    pt = _caption(hwnd, front)
    if not pt:
        return False
    origin = win32api.GetCursorPos()
    try:
        win32api.SetCursorPos(pt)
        time.sleep(0.035)
        if (
            _caption(hwnd, front) != pt
            or win32api.GetCursorPos() != pt
            or win32gui.WindowFromPoint(pt) != hwnd
            or win32gui.GetForegroundWindow() != front
            or win32gui.IsWindowVisible(front)
            or held(_BLOCKING_KEYS)
        ):
            return False
        return press(0)
    finally:
        if win32api.GetCursorPos() == pt:
            win32api.SetCursorPos(origin)


class FocusRecovery:
    """Allow one title-bar attempt per gap, after two failures on the same hidden window."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.hidden = None
        self.attempted = False
        self.caption_pressed = False

    def __call__(self, previous):
        prior = self.hidden
        self.hidden = None
        self.caption_pressed = False

        def recover(hwnd, front):
            self.hidden = hwnd, front
            if self.attempted or prior != self.hidden:
                return False
            self.attempted = True
            self.caption_pressed = _activate_caption(hwnd, front)
            return self.caption_pressed

        return request_focus(previous, recover=recover)


def request_focus(previous, *, recover=None):
    """Return only the activation outcome, never another window's title or contents."""
    if QApplication.activeModalWidget() or QApplication.activePopupWidget():
        return "助手弹窗尚未关闭"
    try:
        hwnd = previous
        if not hwnd or not _client(hwnd):
            candidates = []

            def collect(handle, _):
                if _client(handle):
                    candidates.append(handle)
                return True

            win32gui.EnumWindows(collect, None)
            if len(candidates) != 1:
                return "找不到可激活的雀魂窗口" if not candidates else "存在多个雀魂窗口"
            hwnd = candidates[0]
        if not _client(hwnd):
            return "雀魂窗口已变化"
        minimized = win32gui.IsIconic(hwnd)
        if minimized:
            _show_async(hwnd, win32con.SW_RESTORE)
        front = win32gui.GetForegroundWindow()
        if front != hwnd:
            try:
                win32gui.SetForegroundWindow(hwnd)
            except win32gui.error:
                pass
            # Some Windows builds return zero without setting a last error.
            # Verify the effect even if SetForegroundWindow did not raise.
            if not minimized and win32gui.GetForegroundWindow() != hwnd and _client(hwnd):
                _show_async(hwnd, win32con.SW_SHOW)
        if minimized:
            return "已请求还原最小化窗口"
        if win32gui.GetForegroundWindow() == hwnd:
            return "雀魂已在前台"
        if (
            front
            and win32gui.GetForegroundWindow() == front
            and win32gui.IsWindow(front)
            and not win32gui.IsWindowVisible(front)
        ):
            if recover and previous == hwnd and recover(hwnd, front):
                return "前台窗口不可见，已点雀魂标题栏"
            return "前台窗口不可见，等待切回"
        return "切回请求暂未生效" if front else "无可用前台窗口"
    except (win32gui.error, OSError):
        # Window closed or activation declined. The next check retries.
        return "系统暂未允许激活雀魂"
