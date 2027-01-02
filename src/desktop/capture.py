"""Only sample a visible, foreground Mahjong Soul client, on its own monitor."""

import ctypes
import os
from ctypes import wintypes

import numpy as np
import psutil
import win32con
import win32gui
import win32process
from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QGuiApplication, QImage

GAME = {"jantama_mahjongsoul.exe", "mahjongsoul.exe", "jantama.exe", "majsoul.exe"}
_dwm_attribute = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute
_dwm_attribute.argtypes = (wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD)
_dwm_attribute.restype = ctypes.c_long
DWMWA_CLOAKED = 14


class WindowCovered(Exception):
    """The game owns focus but is not the only surface inside its client."""


def _cloaked(hwnd):
    value = wintypes.DWORD()
    return _dwm_attribute(
        hwnd, DWMWA_CLOAKED, ctypes.byref(value), ctypes.sizeof(value)
    ) == 0 and bool(value.value)


def is_game_window(hwnd):
    """Check identity independently of focus, including minimized clients."""
    if not hwnd or not win32gui.IsWindowVisible(hwnd):
        return False
    title = win32gui.GetWindowText(hwnd).strip().lower()
    if not any(t in title for t in ("雀魂", "mahjong soul", "mahjongsoul", "じゃんたま")):
        return False
    pid = win32process.GetWindowThreadProcessId(hwnd)[1]
    return psutil.Process(pid).name().lower() in GAME


def foreground():
    try:
        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or win32gui.IsIconic(hwnd) or not is_game_window(hwnd):
            return None
        x, y = win32gui.ClientToScreen(hwnd, (0, 0))
        _, _, w, h = win32gui.GetClientRect(hwnd)
        if w < 640 or h < 350:
            return None
        return hwnd, x, y, w, h
    except Exception:
        return None


def unobstructed(rect):
    """A foreground change can precede the previous window's disappearance."""
    hwnd, x, y, w, h = rect
    try:
        above = hwnd
        # Cap the walk in case another window changes the Z order mid-check.
        for _ in range(128):
            above = win32gui.GetWindow(above, win32con.GW_HWNDPREV)
            if not above:
                return True
            if not win32gui.IsWindowVisible(above) or win32gui.IsIconic(above):
                continue
            left, top, right, bottom = win32gui.GetWindowRect(above)
            if min(x + w, right) <= max(x, left) or min(y + h, bottom) <= max(y, top):
                continue
            pid = win32process.GetWindowThreadProcessId(above)[1]
            if (
                pid == os.getpid()
                and win32gui.GetWindowLong(above, win32con.GWL_EXSTYLE)
                & win32con.WS_EX_TRANSPARENT
            ):
                continue  # The assistant's own click-through markers.
            if (
                pid == win32process.GetWindowThreadProcessId(hwnd)[1]
                and win32gui.GetClassName(above) == "MicrosoftWindowsTooltip"
            ):
                continue
            if not _cloaked(above):
                return False
    except (win32gui.error, OSError):
        pass
    return False


def capture(rect):
    hwnd, x, y, w, h = rect
    if w * h > 20000000:
        return None
    screen = QGuiApplication.screenAt(QPoint(x + w // 2, y + h // 2))
    if screen is None or foreground() != rect:
        return None
    if not unobstructed(rect):
        raise WindowCovered
    # Qt on Windows copies the visible client area. Do not include the title bar.
    # The backing surface of a Unity window may retain a frozen frame.
    # Sample only the foreground client rectangle in visible screen coordinates.
    geom = screen.geometry()
    if not geom.contains(x, y) or not geom.contains(x + w - 1, y + h - 1):
        return None
    pix = screen.grabWindow(0, x - geom.x(), y - geom.y(), w, h)
    if foreground() != rect or pix.isNull():
        return None
    if not unobstructed(rect):
        raise WindowCovered
    img = pix.toImage().convertToFormat(QImage.Format_RGB32)
    if img.width() != w or img.height() != h:
        return None
    ptr = img.bits()
    ptr.setsize(img.sizeInBytes())
    frame = np.frombuffer(ptr, np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, :3].copy()
    return frame
