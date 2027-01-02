"""A look-alike window, dialog, or stale handle must never receive activation."""

import os
import unittest
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import DEFAULT, call, patch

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
                        "IsWindow",
                        "WindowFromPoint",
                        "ClientToScreen",
                        "GetClientRect",
                        "SendMessageTimeout",
                        "GetWindowRect",
                        "IsIconic",
                        "EnumWindows",
                        "SetForegroundWindow",
                    )
                },
            )
        )
        self.show = patches.enter_context(patch.object(focus, "_show_async"))
        self.api = patches.enter_context(patch.object(focus, "win32api"))
        self.press = patches.enter_context(patch.object(focus, "press"))
        self.held = patches.enter_context(patch.object(focus, "held", return_value=False))
        self.clear = patches.enter_context(
            patch.object(focus, "unobstructed", return_value=True)
        )
        patches.enter_context(patch.object(focus, "time"))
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

    def hidden_window(self):
        gui = focus.win32gui
        gui.IsWindowVisible.side_effect = lambda hwnd: hwnd == 3
        gui.WindowFromPoint.return_value = 3
        gui.ClientToScreen.return_value = (-1920, -1009)
        gui.GetClientRect.return_value = (0, 0, 1920, 1009)
        gui.GetWindowRect.return_value = (-1920, -1033, 0, 0)
        gui.SendMessageTimeout.return_value = (1, focus.win32con.HTCAPTION)
        self.api.GetCursorPos.side_effect = [(120, 100), (-960, -1021), (-960, -1021)] * 2
        return focus.FocusRecovery()

    def test_one_caption_press_per_gap_only_after_same_hidden_owner_and_denied_activation(self):
        recover = self.hidden_window()
        for _ in range(2):
            self.assertIn("不可见", recover(3))
            self.assertFalse(recover.caption_pressed)
            self.api.SetCursorPos.assert_not_called()
            self.assertIn("已点雀魂标题栏", recover(3))
            self.assertTrue(recover.caption_pressed)
            for _ in range(3):
                recover(3)
                self.assertFalse(recover.caption_pressed)
            self.press.assert_called_once_with(0)
            self.assertEqual(
                self.api.SetCursorPos.call_args_list, [call((-960, -1021)), call((120, 100))]
            )
            self.assertEqual(focus.win32gui.SendMessageTimeout.call_count, 2)
            packed = focus.win32gui.SendMessageTimeout.call_args.args[3]
            self.assertEqual((packed & 65535, packed >> 16), (65536 - 960, -1021))
            recover.reset()
            self.api.SetCursorPos.reset_mock()
            self.press.reset_mock()
            focus.win32gui.SendMessageTimeout.reset_mock()

    def test_visible_or_changed_foreground_and_unknown_client_cannot_arm_a_press(self):
        recover = self.hidden_window()
        gui = focus.win32gui
        for previous in [None, None, 2, 2, 3]:
            recover(previous)
        gui.GetForegroundWindow.return_value = 7
        recover(3)
        gui.IsWindowVisible.side_effect = None
        for _ in range(3):
            recover(3)
        self.api.SetCursorPos.assert_not_called()
        self.press.assert_not_called()

    def test_caption_must_be_clear_and_unchanged_at_commit(self):
        gui = focus.win32gui
        for reason in (
            "held",
            "late_key",
            "covered",
            "client",
            "cursor",
            "popup",
            "borderless",
            "timeout",
        ):
            with self.subTest(reason=reason):
                recover = self.hidden_window()
                self.held.side_effect = [False, False, True] if reason == "late_key" else None
                self.held.return_value = reason == "held"
                self.clear.return_value = reason != "covered"
                gui.WindowFromPoint.side_effect = [3, 3, 2] if reason == "popup" else None
                if reason == "client":
                    gui.SendMessageTimeout.return_value = (1, focus.win32con.HTCLIENT)
                elif reason == "timeout":
                    gui.SendMessageTimeout.return_value = (0, 0)
                elif reason == "cursor":
                    self.api.GetCursorPos.side_effect = [(10, 20), (12, 80), (13, 90)]
                elif reason == "borderless":
                    gui.GetWindowRect.return_value = (-1920, -1009, 0, 0)
                recover(3)
                recover(3)
                self.press.assert_not_called()
                if reason == "cursor":
                    self.api.SetCursorPos.assert_called_once_with((-960, -1021))
                self.api.SetCursorPos.reset_mock()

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
