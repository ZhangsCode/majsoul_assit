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
    """Prefer the last table. With no known table, require a unique match."""
    if QApplication.activeModalWidget() or QApplication.activePopupWidget():
        return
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
                return
            hwnd = candidates[0]
        if not _client(hwnd):
            return
        minimized = win32gui.IsIconic(hwnd)
        if minimized:
            _show_async(hwnd, win32con.SW_RESTORE)
        if win32gui.GetForegroundWindow() != hwnd:
            try:
                win32gui.SetForegroundWindow(hwnd)
            except win32gui.error:
                # Ask the client's own window queue to activate it in its
                # current size. SW_RESTORE above already requests activation.
                if not minimized and _client(hwnd):
                    _show_async(hwnd, win32con.SW_SHOW)
    except (win32gui.error, OSError):
        # Window closed or activation declined. The next check retries.
        return
