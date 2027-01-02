"""An app-lifetime F8 toggle and a separately armed, foreground-only mouse."""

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
TOGGLE = win32con.VK_F8
MOD_NOREPEAT = 0x4000


class ToggleKey(QAbstractNativeEventFilter):
    def __init__(self):
        super().__init__()
        self.registered = False
        self.callback = None

    def bind(self, callback):
        self.callback = callback
        if self.registered:
            return True
        app = QCoreApplication.instance()
        if app is None or not USER.RegisterHotKey(None, ID, MOD_NOREPEAT, TOGGLE):
            return False
        try:
            app.installNativeEventFilter(self)
        except Exception:
            USER.UnregisterHotKey(None, ID)
            raise
        self.registered = True
        return True

    def close(self):
        self.callback = None
        if self.registered:
            self.registered = False
            USER.UnregisterHotKey(None, ID)
            app = QCoreApplication.instance()
            if app is not None:
                app.removeNativeEventFilter(self)

    def nativeEventFilter(self, event_type, message):
        msg = wintypes.MSG.from_address(int(message))
        if (
            self.registered
            and self.callback
            and msg.message == win32con.WM_HOTKEY
            and msg.wParam == ID
            and ((msg.lParam >> 16) & 0xFFFF) == TOGGLE
        ):
            self.callback()
            return True, 0
        return False, 0


def held(keys):
    return any(win32api.GetAsyncKeyState(k) & 0x8000 for k in keys)


def _send(flag):
    packet = Input(0, MouseInput(0, 0, 0, flag, 0, 0))
    return USER.SendInput(1, ctypes.byref(packet), ctypes.sizeof(packet)) == 1


def press(duration):
    """Always release even on an interrupted hold or a failed SendInput."""
    if not _send(win32con.MOUSEEVENTF_LEFTDOWN):
        return False
    released = False
    try:
        if duration:
            time.sleep(duration)
    finally:
        try:
            released = _send(win32con.MOUSEEVENTF_LEFTUP)
        finally:
            if not released:
                win32api.mouse_event(win32con.MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                raise OSError("鼠标释放状态待确认")
    return True


class WindowsPointer:
    def __init__(self):
        self.hotkey = ToggleKey()
        self.active = False
        self.origin = None
        self.aimed = None
        self.restored = None

    def arm(self):
        if self.active:
            return True
        # Registration persists while in hint mode so F8 can switch back on.
        if not self.hotkey.callback or not self.hotkey.bind(self.hotkey.callback):
            return False
        self.active = True
        return True

    def disarm(self):
        self.aimed = self.origin = self.restored = None
        self.active = False

    def interrupted(self, *, mouse=True):
        return (
            not self.active
            or held((TOGGLE,))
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
        self.aimed = self.origin = None
        self.restored = None
        if not self._valid(rect, point):
            return False
        self.origin = win32api.GetCursorPos()
        self.aimed = (rect, point)
        xy = win32gui.ClientToScreen(rect[0], point)
        win32api.SetCursorPos(xy)
        # GetCursorPos immediately after SetCursorPos can still see the
        # previous location. Verify the exact pixel after the event loop
        # resumes, then again immediately before sending a press.
        return True

    def arrived(self, rect, point):
        return (
            self.aimed == (rect, point)
            and self._valid(rect, point)
            and win32api.GetCursorPos() == (rect[1] + point[0], rect[2] + point[1])
        )

    def click(self, rect, point):
        return self._click(rect, point, 0.050)

    def click_resume(self, rect, point):
        """After a long loss of focus the first Unity frames can be slow."""
        return self._click(rect, point, 0.180)

    def _click(self, rect, point, duration):
        if (
            not self.arrived(rect, point)
            or self.interrupted()
            or win32gui.GetForegroundWindow() != rect[0]
        ):
            return False
        # Keep down/up on distinct Unity frames.
        return press(duration)

    def restore(self):
        self.restored = None
        if self.aimed is not None:
            rect, point = self.aimed
            xy = (rect[1] + point[0], rect[2] + point[1])
            if not self.interrupted() and foreground() == rect and win32api.GetCursorPos() == xy:
                win32api.SetCursorPos(self.origin)
                self.restored = (rect, self.origin)
        self.aimed = self.origin = None

    def clear_of_hand(self, rect):
        """A lifted tile under the cursor may be just a hover, never a selection."""
        if self.restored is None or self.interrupted() or foreground() != rect:
            return False
        x, y = win32api.GetCursorPos()
        if self.restored != (rect, (x, y)):
            self.restored = None
            return False
        _, left, top, w, h = rect
        s = min(h, w * 9 / 16)
        return y - top < (h + s) / 2 - 0.22 * s or abs(x - left - w / 2) > 0.72 * s
