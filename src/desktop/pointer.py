"""Foreground-only Win32 input. Nothing is registered until the user opts in."""

import ctypes
import time
from ctypes import wintypes

import win32api
import win32con
import win32gui
from PyQt5.QtCore import QAbstractNativeEventFilter, QCoreApplication

from .capture import foreground


class MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class Input(ctypes.Structure):
    # MOUSEINPUT is the largest member of the Win32 INPUT union.
    _fields_ = [("type", wintypes.DWORD), ("mi", MouseInput)]


USER = ctypes.WinDLL("user32", use_last_error=True)
USER.SendInput.argtypes = (wintypes.UINT, ctypes.POINTER(Input), ctypes.c_int)
USER.SendInput.restype = wintypes.UINT
USER.RegisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT)
USER.RegisterHotKey.restype = wintypes.BOOL
USER.UnregisterHotKey.argtypes = (wintypes.HWND, ctypes.c_int)
USER.UnregisterHotKey.restype = wintypes.BOOL
ID = 0x5472
STOP = win32con.VK_F8
MOD_NOREPEAT = 0x4000


class StopKey(QAbstractNativeEventFilter):
    def __init__(self):
        super().__init__()
        self.pressed = False

    def nativeEventFilter(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if msg.message == win32con.WM_HOTKEY and msg.wParam == ID:
            self.pressed = True
            return True, 0
        return False, 0


def held(keys):
    return any(win32api.GetAsyncKeyState(k) & 0x8000 for k in keys)


def _send(flag):
    packet = Input(0, MouseInput(0, 0, 0, flag, 0, 0))
    return USER.SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) == 1


class WindowsPointer:
    def __init__(self):
        self.hotkey = StopKey()
        self.active = False
        self.origin = None
        self.aimed = None

    def arm(self):
        if self.active:
            return True
        self.hotkey.pressed = False
        if not USER.RegisterHotKey(None, ID, MOD_NOREPEAT, STOP):
            return False
        self.active = True
        QCoreApplication.instance().installNativeEventFilter(self.hotkey)
        return True

    def disarm(self):
        self.aimed = self.origin = None
        if self.active:
            self.active = False
            USER.UnregisterHotKey(None, ID)
            QCoreApplication.instance().removeNativeEventFilter(self.hotkey)

    def interrupted(self, *, mouse=True):
        return (
            not self.active
            or self.hotkey.pressed
            or held((STOP, win32con.VK_ESCAPE))
            or (mouse and held((win32con.VK_LBUTTON, win32con.VK_RBUTTON, win32con.VK_MBUTTON)))
        )

    def _valid(self, rect, point):
        hwnd, x, y, w, h = rect
        u, v = point
        if (
            self.interrupted()
            or held(
                (
                    win32con.VK_MENU,
                    win32con.VK_CONTROL,
                    win32con.VK_SHIFT,
                    win32con.VK_LWIN,
                    win32con.VK_RWIN,
                )
            )
            or not (0 < u < w - 1 and 0 < v < h - 1)
            or foreground() != rect
        ):
            return False
        # A floating panel or a different process over the game vetoes a click.
        return (
            win32gui.ClientToScreen(hwnd, point) == (x + u, y + v)
            and win32gui.WindowFromPoint((x + u, y + v)) == hwnd
        )

    def aim(self, rect, point):
        if not self._valid(rect, point):
            return False
        self.origin = win32api.GetCursorPos()
        self.aimed = (rect, point)
        xy = win32gui.ClientToScreen(rect[0], point)
        win32api.SetCursorPos(xy)
        return win32api.GetCursorPos() == xy

    def click(self, rect, point):
        if self.aimed != (rect, point) or not self._valid(rect, point):
            return False
        xy = (rect[1] + point[0], rect[2] + point[1])
        if (
            win32api.GetCursorPos() != xy
            or self.interrupted()
            or win32gui.GetForegroundWindow() != rect[0]
        ):
            return False
        # Keep down/up on distinct Unity frames. Always release, even if
        # focus, the pointer, or the hotkey changes during the short hold.
        if not _send(win32con.MOUSEEVENTF_LEFTDOWN):
            return False
        try:
            time.sleep(0.050)
        finally:
            if not _send(win32con.MOUSEEVENTF_LEFTUP):
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                raise OSError("鼠标释放状态待确认")
        return True

    def restore(self):
        if self.aimed is not None:
            rect, point = self.aimed
            xy = (rect[1] + point[0], rect[2] + point[1])
            if not self.interrupted() and foreground() == rect and win32api.GetCursorPos() == xy:
                win32api.SetCursorPos(self.origin)
        self.aimed = self.origin = None
