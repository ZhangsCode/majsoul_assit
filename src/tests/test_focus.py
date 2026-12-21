"""A look-alike window, dialog, or stale handle must never receive activation."""

import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import DEFAULT, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from desktop import focus
from PyQt5.QtWidgets import QApplication


class TestGameFocus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        gui = focus.win32gui
        patches = ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(
            patch.multiple(
                gui,
                **{
                    name: DEFAULT
                    for name in (
                        "GetClassName",
                        "GetWindow",
                        "GetWindowText",
                        "IsWindowVisible",
                        "IsWindowEnabled",
                        "GetForegroundWindow",
                        "IsIconic",
                        "EnumWindows",
                        "SetForegroundWindow",
                    )
                }
            )
        )
        self.show = patches.enter_context(patch.object(focus, "_show_async"))
        patches.enter_context(
            patch(
                "desktop.capture.win32process.GetWindowThreadProcessId",
                side_effect=lambda hwnd: (1, hwnd),
            )
        )
        process = patches.enter_context(patch("desktop.capture.psutil.Process"))
        process.side_effect = lambda pid: SimpleNamespace(
            name=lambda: "other.exe" if pid == 1 else "jantama.exe"
        )
        self.handles = [1, 2, 3]
        gui.EnumWindows.side_effect = lambda cb, arg: [cb(h, arg) for h in self.handles]
        gui.GetClassName.return_value = "UnityWndClass"
        gui.GetWindowText.return_value = "雀魂麻將"
        gui.GetWindow.side_effect = lambda hwnd, flag: 3 if hwnd == 2 else 0
        gui.GetForegroundWindow.return_value = 1
        gui.IsIconic.return_value = False

    def test_check_identity_again_and_restore_only_game(self):
        gui = focus.win32gui
        gui.IsIconic.return_value = True
        focus.request_focus(1)
        self.show.assert_called_once_with(3, focus.win32con.SW_RESTORE)
        gui.SetForegroundWindow.assert_called_once_with(3)

    def test_ambiguous_clients_require_known_target(self):
        self.handles.append(4)
        focus.request_focus(None)
        focus.win32gui.SetForegroundWindow.assert_not_called()
        focus.request_focus(4)
        focus.win32gui.SetForegroundWindow.assert_called_once_with(4)

    def test_denied_request_preserves_window_size(self):
        gui = focus.win32gui
        gui.SetForegroundWindow.side_effect = gui.error(0, "SetForegroundWindow", "")
        focus.request_focus(3)
        self.show.assert_called_once_with(3, focus.win32con.SW_SHOW)
