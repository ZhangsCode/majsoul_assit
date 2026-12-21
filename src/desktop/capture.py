"""Only sample a visible, foreground Mahjong Soul client, on its own monitor."""

import numpy as np
import psutil
import win32gui
import win32process
from PyQt5.QtCore import QPoint
from PyQt5.QtGui import QGuiApplication, QImage

GAME = {"jantama_mahjongsoul.exe", "mahjongsoul.exe", "jantama.exe", "majsoul.exe"}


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


def capture(rect):
    hwnd, x, y, w, h = rect
    if w * h > 20000000:
        return None
    screen = QGuiApplication.screenAt(QPoint(x + w // 2, y + h // 2))
    if screen is None or foreground() != rect:
        return None
    # Qt on Windows copies the visible client area. Do not include the title bar.
    # The backing surface of a Unity window may retain a frozen frame.
    # Sample only the foreground client rectangle in visible screen coordinates.
    geom = screen.geometry()
    if not geom.contains(x, y) or not geom.contains(x + w - 1, y + h - 1):
        return None
    pix = screen.grabWindow(0, x - geom.x(), y - geom.y(), w, h)
    if foreground() != rect or pix.isNull():
        return None
    img = pix.toImage().convertToFormat(QImage.Format_RGB32)
    if img.width() != w or img.height() != h:
        return None
    ptr = img.bits()
    ptr.setsize(img.sizeInBytes())
    frame = np.frombuffer(ptr, np.uint8).reshape(h, img.bytesPerLine() // 4, 4)[:, :w, :3].copy()
    return frame
