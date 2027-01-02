"""Request activation of a verified Mahjong Soul client without sending input."""

import ctypes
from ctypes import wintypes

import psutil
import win32con
import win32gui
from PyQt5.QtWidgets import QApplication

from .capture import is_game_window

_show_async = ctypes.WinDLL("user32").ShowWindowAsync
_show_async.argtypes = (wintypes.HWND, ctypes.c_int)
_show_async.restype = wintypes.BOOL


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


def request_focus(previous):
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
        return "切回请求暂未生效" if front else "无可用前台窗口"
    except (win32gui.error, OSError):
        # Window closed or activation declined. The next check retries.
        return "系统暂未允许激活雀魂"
