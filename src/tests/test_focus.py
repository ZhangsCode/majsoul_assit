"""A look-alike window, dialog, or stale handle must never receive activation."""

import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import DEFAULT, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from desktop import capture, focus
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

    def test_silent_foreground_denial_and_confirmed_success(self):
        gui = focus.win32gui
        gui.SetForegroundWindow.return_value = 0
        self.assertIn("暂未生效", focus.request_focus(3))
        self.show.assert_called_once_with(3, focus.win32con.SW_SHOW)
        self.show.reset_mock()
        gui.GetForegroundWindow.side_effect = [1, 3, 3]
        self.assertIn("已在前台", focus.request_focus(3))
        self.show.assert_not_called()

    def test_occlusion_detector_ignores_own_marker_and_cloaked_windows_only(self):
        rect = (3, 0, 23, 1920, 1009)
        gui = focus.win32gui
        gui.GetWindow.side_effect = lambda h, _: {3: 2, 2: 1, 1: 0}[h]
        with (
            patch.object(gui, "GetWindowRect", return_value=(100, 100, 450, 555)) as bounds,
            patch.object(gui, "GetWindowLong", return_value=focus.win32con.WS_EX_TRANSPARENT),
            patch.object(capture.os, "getpid", return_value=2),
            patch.object(capture, "_cloaked", return_value=False) as hidden,
        ):
            self.assertFalse(capture.unobstructed(rect))
            hidden.assert_called_once_with(1)
            hidden.return_value = True
            self.assertTrue(capture.unobstructed(rect))
            hidden.return_value = False
            bounds.return_value = (1920, 0, 2000, 100)
            self.assertTrue(capture.unobstructed(rect))

    def test_surface_appears_while_game_is_still_foreground(self):
        rect = (3, 0, 23, 1920, 1009)
        with (
            patch.object(capture, "foreground", return_value=rect),
            patch.object(capture, "unobstructed", side_effect=[False, True, False]),
            patch.object(capture.QGuiApplication, "screenAt") as screen,
        ):
            screen.return_value.grabWindow.return_value.isNull.return_value = False
            with self.assertRaises(capture.WindowCovered):
                capture.capture(rect)
            screen.return_value.grabWindow.assert_not_called()
            with self.assertRaises(capture.WindowCovered):
                capture.capture(rect)
            screen.return_value.grabWindow.return_value.toImage.assert_not_called()
