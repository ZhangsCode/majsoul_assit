"""Test the real Qt timer and delayed press with injected, in-memory frames."""

import ctypes
import os
from unittest import TestCase, mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget
import numpy as np
from desktop.autoplay import Autoplay, ARM_LIMIT, PRESS_AGE, SAMPLE_MS as AUTO_MS
from desktop.session import Session, SAMPLE_MS
from desktop import pointer as native
from presentation.panel import Panel
from test_click_frames import input_board
from test_execution import read, position
from test_session import StubPipeline


class LocalPad(QWidget):
    """An offscreen Qt widget. All generated mouse events are addressed to it."""

    def __init__(self):
        super().__init__()
        self.events = []
        self.resize(1920, 1009)

    def mousePressEvent(self, event):
        self.events.append(("down", event.x(), event.y()))

    def mouseReleaseEvent(self, event):
        self.events.append(("up", event.x(), event.y()))


class TestPointer:
    def __init__(self, pad):
        self.pad = pad
        self.target = None
        self.acquired = False
        self.interrupt = False
        self.overlap = False
        self.busy_key = False

    def arm(self):
        self.acquired = not self.busy_key
        return self.acquired

    def disarm(self):
        self.acquired = False
        self.target = None

    def interrupted(self, *, mouse=True):
        return self.interrupt

    def aim(self, rect, point):
        if self.overlap:
            return False
        self.target = (rect, point)
        return True

    def click(self, rect, point):
        if self.target != (rect, point) or self.overlap or not self.acquired:
            return False
        QTest.mouseClick(self.pad, Qt.LeftButton, Qt.NoModifier, QPoint(*point))
        return True

    def restore(self):
        self.target = None


class TestAutoplay(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.now = 10.0
        self.rect = (123, -1920, 23, 1920, 1009)
        self.visible = self.rect
        self.pad = LocalPad()
        self.addCleanup(self.pad.close)
        self.mouse = TestPointer(self.pad)
        self.pic = input_board()
        self.live = self.pic
        self.item = read(position())
        self.args = dict(
            grab=lambda _: self.live, locate=lambda: self.visible, clock=lambda: self.now
        )
        self.player = Autoplay(self.mouse, **self.args)
        self.addCleanup(self.player.stop)
        self.history = []
        self.player.changed.connect(lambda on, note: self.history.append((on, note)))

    def one(self):
        self.now += 0.325
        return self.player.process(self.rect, self.item, self.now - 0.125, self.pic)

    def begin(self):
        self.player.arm()
        self.one()
        self.assertFalse(self.player.busy)
        self.one()
        self.assertTrue(self.player.busy, self.history)

    def test_default_off_and_stop_key_failure(self):
        self.one()
        self.one()
        self.assertIsNone(self.mouse.target)
        self.mouse.busy_key = True
        self.player.arm()
        self.assertFalse(self.player.active)
        self.assertIn("F8", self.history[-1][1])
        self.assertFalse(self.pad.events)

    def test_real_qt_dispatched_once_then_restored(self):
        self.begin()
        self.assertIsNotNone(self.mouse.target)
        self.assertFalse(self.pad.events)
        QTest.qWait(245)
        self.assertIsNone(self.mouse.target)
        for _ in range(5):
            self.one()
        self.assertEqual(self.pad.events, [("down", 581, 924), ("up", 581, 924)])
        self.assertFalse(self.player.busy)
        self.assertTrue(self.player.active)

    def test_interrupt_or_switch_at_each_stage(self):
        for event in ("hotkey", "foreground", "occlusion", "geometry", "manual", "late", "changed"):
            with self.subTest(event=event):
                self.mouse.interrupt = self.mouse.overlap = False
                self.visible = self.rect
                self.live = self.pic
                self.begin()
                if event == "hotkey":
                    self.mouse.interrupt = True
                elif event == "foreground":
                    self.visible = None
                elif event == "occlusion":
                    self.mouse.overlap = True
                elif event == "geometry":
                    self.visible = (123, 0, 23, 1920, 1009)
                elif event == "manual":
                    self.mouse.target = None
                elif event == "late":
                    self.now += PRESS_AGE + 0.1
                elif event == "changed":
                    self.live = np.zeros_like(self.pic)
                self.player._commit()
                self.assertFalse(self.pad.events)
                if event not in ("late", "changed"):
                    self.assertFalse(self.player.active)
                self.player.stop()

    def test_arming_expires_before_and_after_focus(self):
        for target in (None, self.rect):
            self.visible = target
            self.player.arm()
            self.now += ARM_LIMIT + 0.01
            self.player.review(target)
            self.assertFalse(self.player.active)
            self.assertFalse(self.mouse.acquired)

    def test_no_aim_when_image_changed(self):
        self.player.arm()
        self.one()
        self.live = np.zeros_like(self.pic)
        self.one()
        self.assertIsNone(self.mouse.target)
        self.assertFalse(self.player.busy)

    def test_recent_reason_stays_on_waiting_frame(self):
        p = Panel("测试")
        self.addCleanup(p.close)
        frames = []
        p.markers.present = lambda rect, item, *opts: frames.append(item)
        p.automatic(True, "等待牌面变化")
        p.receipt("立直", read(position(actions=("立直", "过")), "立直", reason="保留三色同顺"))
        p.receipt("舍牌", self.item)
        wait = read(position("23499m234p24s222z"), "等待", [], None)
        p.present(self.rect, wait)
        self.assertIn("保留三色同顺", frames[-1]["previous"])
        p.automatic(False, "已停止")
        p.present(self.rect, wait)
        self.assertNotIn("previous", frames[-1])

    def test_panel_coordinator_pause_focus_close(self):
        p = Panel("测试")
        self.addCleanup(p.close)
        p.markers.present = lambda *args: None
        pipeline = StubPipeline()
        pipeline.process = lambda frame, stamp: self.item
        s = Session(pipeline, p, player=self.player, **self.args)
        self.addCleanup(s.close)
        p.autoChanged.connect(s.set_automatic)
        self.player.changed.connect(p.automatic)
        self.player.clicked.connect(p.receipt)
        p.pauseChanged.connect(s.set_paused)
        p.closing.connect(s.close)
        s.start()
        self.assertFalse(p.auto.isChecked())
        self.assertEqual(s.tick.interval(), SAMPLE_MS)
        p.auto.click()
        self.assertTrue(self.player.active)
        self.assertEqual(s.tick.interval(), AUTO_MS)
        for _ in range(2):
            self.now += 0.325
            s.sample()
            for _ in range(30):
                if not s.pending:
                    break
                QTest.qWait(3)
            self.assertFalse(s.pending)
        self.assertTrue(self.player.busy)
        p.toggle.click()
        self.assertFalse(self.player.active or self.mouse.acquired or p.auto.isChecked())
        QTest.qWait(140)
        self.assertFalse(self.pad.events)
        p.toggle.click()
        self.assertFalse(self.player.active)
        p.auto.click()
        self.visible = None
        s.review()
        self.assertFalse(self.player.active or p.auto.isChecked())
        self.visible = self.rect
        s.review()
        self.assertFalse(self.player.active)
        p.auto.click()
        p.close()
        self.assertFalse(self.player.active or self.mouse.acquired)
        self.assertTrue(s.closing)


class TestWin32Boundary(TestCase):
    """Mock the operating system before constructing the driver. Never emit real input."""

    def setUp(self):
        self.win = mock.patch.multiple(
            native,
            win32api=mock.DEFAULT,
            win32gui=mock.DEFAULT,
            foreground=mock.DEFAULT,
            USER=mock.DEFAULT,
            time=mock.DEFAULT,
        )
        self.os_api = self.win.start()
        self.addCleanup(self.win.stop)
        self.hwnd = 123
        self.rect = (123, -1600, 65, 1600, 900)
        self.pt = (100, 600)
        self.xy = (-1500, 665)
        self.gui = self.os_api["win32gui"]
        self.api = self.os_api["win32api"]
        self.user = self.os_api["USER"]
        self.os_api["foreground"].return_value = self.rect
        self.gui.ClientToScreen.return_value = self.xy
        self.gui.WindowFromPoint.return_value = self.hwnd
        self.gui.GetForegroundWindow.return_value = self.hwnd
        self.api.GetCursorPos.return_value = self.xy
        self.api.GetAsyncKeyState.return_value = 0
        self.flags = []

        def emit(n, ptr, sz):
            self.assertEqual((n, sz), (1, 40 if ctypes.sizeof(ctypes.c_void_p) == 8 else 28))
            packet = ctypes.cast(ptr, ctypes.POINTER(native.Input)).contents
            self.flags.append((packet.type, packet.mi.dwFlags))
            return 1

        self.user.SendInput.side_effect = emit
        self.driver = native.WindowsPointer()
        self.driver.active = True

    def test_negative_monitor_and_pressed_pair(self):
        self.assertTrue(self.driver.aim(self.rect, self.pt))
        self.api.SetCursorPos.assert_called_once_with(self.xy)
        self.assertTrue(self.driver.click(self.rect, self.pt))
        self.assertEqual(self.flags, [(0, 2), (0, 4)])

    def test_release_even_if_wait_is_interrupted(self):
        self.os_api["time"].sleep.side_effect = RuntimeError("interrupted")
        self.assertTrue(self.driver.aim(self.rect, self.pt))
        with self.assertRaises(RuntimeError):
            self.driver.click(self.rect, self.pt)
        self.assertEqual(self.flags, [(0, 2), (0, 4)])

    def test_never_press_behind_overlay_or_after_manual_change(self):
        self.assertFalse(self.driver.aim(self.rect, (-1, 40)))
        self.gui.WindowFromPoint.return_value = 234
        self.assertFalse(self.driver.aim(self.rect, self.pt))
        self.gui.WindowFromPoint.return_value = self.hwnd
        self.assertTrue(self.driver.aim(self.rect, self.pt))
        self.api.GetCursorPos.return_value = (-1499, 665)
        self.assertFalse(self.driver.click(self.rect, self.pt))
        self.api.GetCursorPos.return_value = self.xy
        self.gui.GetForegroundWindow.return_value = 222
        self.assertFalse(self.driver.click(self.rect, self.pt))
        self.assertFalse(self.flags)
