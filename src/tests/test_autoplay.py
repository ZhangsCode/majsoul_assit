"""Test the real Qt timer and delayed press with injected, in-memory frames."""

import ctypes
from dataclasses import replace
import os
from unittest import TestCase, mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication, QWidget
import numpy as np
from core.contracts import Analysis, Observation
from desktop.autoplay import Autoplay, PRESS_AGE, SAMPLE_MS as AUTO_MS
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

    def test_two_tap_discard_only_after_lift_and_recheck(self):
        self.mouse.clear_of_hand = lambda rect: self.mouse.target is None
        receipts = []
        self.player.clicked.connect(lambda label, _: receipts.append(label))
        self.begin()
        self.player.timer.stop()
        self.player._commit()
        self.player.return_timer.stop()
        self.player._return()
        obs = self.item.observation
        boxes = list(obs.layout.boxes)
        x, y, w, h = boxes[3]
        boxes[3] = (x, y - 45, w, h)
        self.item = replace(
            self.item, observation=replace(obs, layout=replace(obs.layout, boxes=tuple(boxes)))
        )
        self.live = self.pic = self.pic.copy()
        face = self.pic[y : y + h, x : x + w].copy()
        self.pic[y : y + h, x : x + w] = 40
        self.pic[y - 45 : y + h - 45, x : x + w] = face
        self.one()
        self.assertFalse(self.player.busy)
        self.one()
        self.assertTrue(self.player.request[-1].confirm)
        self.player.timer.stop()
        self.player._commit()
        self.player.return_timer.stop()
        self.player._return()
        for _ in range(4):
            self.one()
        self.assertEqual(
            self.pad.events,
            [("down", 581, 924), ("up", 581, 924), ("down", 581, 879), ("up", 581, 879)],
        )
        self.assertEqual(receipts, ["舍牌"])

    def test_interrupt_or_switch_at_each_stage(self):
        for event in ("held", "foreground", "occlusion", "geometry", "manual", "late", "changed"):
            with self.subTest(event=event):
                self.mouse.interrupt = self.mouse.overlap = False
                self.visible = self.rect
                self.live = self.pic
                self.begin()
                if event == "held":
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
                self.assertTrue(self.player.active)
                self.assertFalse(self.player.busy)
                self.live = self.pic
                self.visible = self.rect
                self.mouse.interrupt = self.mouse.overlap = False
                self.one()
                self.assertFalse(self.player.busy)
                self.one()
                self.assertTrue(self.player.busy)
                self.player.stop()

    def test_mode_survives_long_idle_before_and_after_focus(self):
        for target in (None, self.rect):
            self.visible = target
            self.player.arm()
            self.now += 7200
            self.player.review(target)
            self.assertTrue(self.player.active and self.mouse.acquired)
        self.one()
        self.one()
        self.assertTrue(self.player.busy)

    def test_rejected_recheck_carries_only_the_actual_failed_image_and_reason(self):
        rejects = []
        self.player.rejected.connect(lambda *args: rejects.append(args))
        self.begin()
        self.player.timer.stop()
        self.live = self.pic.copy()
        self.live[695:815, 780:1140] = 235
        self.player._commit()
        self.assertEqual(len(rejects), 1)
        rect, frame, reason, detail = rejects[0]
        self.assertIsNone(detail)
        self.assertEqual(rect, self.rect)
        self.assertIs(frame, self.live)
        self.assertIn("舍牌 · 按下前 · 手牌上方操作区有变化", reason)
        self.assertFalse(self.pad.events)
        self.player.stop()
        self.live = self.pic
        self.player.arm()
        self.one()
        self.live = self.pic.copy()
        self.live[860:1000, 540:620] = 72
        self.one()
        self.assertIsNone(self.mouse.target)
        self.assertEqual(len(rejects), 2)
        self.assertIn("移动前 · 第 4 张手牌", rejects[-1][2])
        reference, box = rejects[-1][3]
        self.assertIs(reference, self.pic)
        self.assertEqual(box, (538, 866, 86, 135))
        self.assertIs(rejects[-1][1], self.live)

    def test_late_comparison_is_not_a_visual_change_or_a_hover_failure(self):
        rejects = []
        self.player.rejected.connect(lambda *args: rejects.append(args))
        self.begin()
        self.player.timer.stop()

        def slow_grab(_):
            self.now += PRESS_AGE
            return self.pic

        self.player.grab = slow_grab
        self.player._commit()
        self.assertEqual(len(rejects), 1)
        self.assertIn("按下前 · 画面过期", rejects[0][2])
        self.assertIn("805 ms", rejects[0][2])
        self.assertIsNone(self.player.blocked)
        self.assertFalse(self.pad.events)

    def test_no_aim_when_image_changed(self):
        self.player.arm()
        self.one()
        self.live = np.zeros_like(self.pic)
        self.one()
        self.assertIsNone(self.mouse.target)
        self.assertFalse(self.player.busy)

    def test_repeated_rejected_aims_do_not_switch_mode(self):
        self.player.arm()
        for _ in range(2):
            self.live = self.pic
            self.one()
            self.one()
            self.assertIsNotNone(self.player.request)
            self.live = np.zeros_like(self.pic)
            self.player.timer.stop()
            self.player._commit()
        self.assertTrue(self.player.active)
        self.assertFalse(self.pad.events)
        self.live = self.pic
        self.one()
        self.one()
        self.assertFalse(self.player.busy)
        self.assertIsNone(self.mouse.target)
        self.now += 2.7
        self.one()
        self.one()
        self.assertTrue(self.player.busy)

    def test_aim_waits_in_place_once_without_repositioning(self):
        self.mouse.arrived = mock.Mock(side_effect=[False, True])
        with mock.patch.object(self.mouse, "aim", wraps=self.mouse.aim) as aim:
            self.begin()
            self.player.timer.stop()
            self.player._commit()
            self.assertTrue(self.player.busy)
            self.assertFalse(self.pad.events)
            self.player.timer.stop()
            self.player._commit()
            self.assertEqual(self.pad.events, [("down", 581, 924), ("up", 581, 924)])
            aim.assert_called_once()

    def test_unsettled_pointer_does_not_submit_or_survive_stop(self):
        for stop in (False, True):
            with self.subTest(stop=stop):
                self.mouse.arrived = mock.Mock(return_value=False)
                self.begin()
                self.player.timer.stop()
                self.player._commit()
                self.assertTrue(self.player.busy)
                if stop:
                    self.player.stop()
                    self.mouse.arrived.return_value = True
                self.player._commit()
                self.assertFalse(self.player.busy or self.pad.events)
                self.assertEqual(self.player.active, not stop)
                self.player.stop()

    def test_stale_accepted_click_survives_switch_but_new_event_resumes(self):
        self.begin()
        self.player.timer.stop()
        self.player._commit()
        self.assertEqual(len(self.pad.events), 2)
        self.player.review(None)
        self.now += 600
        self.player.review(self.rect)
        for _ in range(3):
            self.one()
        self.assertFalse(self.player.busy)
        self.item = read(position(rivers=("5m", "", "", "")))
        self.one()
        self.one()
        self.assertTrue(self.player.busy)
        self.assertEqual(len(self.pad.events), 2)

    def test_uncertain_click_never_replays_the_same_event(self):
        self.begin()
        self.player.timer.stop()
        with mock.patch.object(self.mouse, "click", side_effect=OSError("release unknown")):
            self.player._commit()
        self.assertTrue(self.player.active)
        for _ in range(3):
            self.one()
        self.assertFalse(self.player.busy)
        self.item = read(position(rivers=("5m", "", "", "")))
        self.one()
        self.one()
        self.assertTrue(self.player.busy)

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

    def test_interruptions_are_visible_even_without_winds_or_idle_hints(self):
        p = Panel("测试")
        self.addCleanup(p.close)
        p.idle.setChecked(False)
        frames = []
        p.markers.present = lambda rect, item, *opts: frames.append(item)
        b = position("135589p23467s55z", actions=("吃", "过"), round=None, seat=None)
        for obs in (Observation(modal=True), Observation(b)):
            p.present(self.rect, Analysis(obs, {"ok": False, "message": "复核中"}))
            self.assertEqual(frames[-1]["action"], "状态")
            self.assertEqual(frames[-1]["indices"], [])
        self.assertEqual(len(frames), 2)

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
        self.assertTrue(self.player.active and self.mouse.acquired and p.auto.isChecked())
        self.assertFalse(self.player.busy)
        QTest.qWait(140)
        self.assertFalse(self.pad.events)
        s.toggle_automatic()
        self.assertFalse(self.player.active or p.auto.isChecked())
        s.toggle_automatic()
        self.assertTrue(self.player.active and p.auto.isChecked())
        self.assertFalse(self.player.busy)
        p.toggle.click()
        self.assertTrue(self.player.active)
        self.visible = None
        s.review()
        self.assertTrue(self.player.active and p.auto.isChecked())
        self.visible = self.rect
        s.review()
        self.assertTrue(self.player.active)
        p.auto.click()
        self.assertFalse(self.player.active)
        p.auto.click()
        p.close()
        self.assertFalse(self.player.active or self.mouse.acquired)
        self.assertTrue(s.closing)

    def test_f8_during_aim_cancels_timer_and_can_start_again(self):
        pipeline = StubPipeline()
        pipeline.process = lambda frame, stamp: self.item
        panel = Panel("测试")
        panel.markers.present = lambda *args: None
        station = Session(pipeline, panel, player=self.player, **self.args)
        self.addCleanup(station.view.close)
        self.addCleanup(station.close)
        station.start()
        station.toggle_automatic()
        self.assertTrue(station.retry.isActive())
        station.retry.stop()
        self.one()
        self.one()
        self.assertTrue(self.player.busy)
        station.toggle_automatic()
        QTest.qWait(135)
        self.assertFalse(self.player.busy or self.player.active or self.mouse.acquired)
        self.assertFalse(self.pad.events)
        station.toggle_automatic()
        self.one()
        self.assertFalse(self.player.busy)
        self.one()
        self.assertTrue(self.player.busy)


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

    def test_hotkey_registered_while_off_and_released_only_on_close(self):
        key = self.driver.hotkey
        self.driver.disarm()
        toggles = []

        def toggle():
            if self.driver.active:
                self.driver.disarm()
            else:
                self.assertTrue(self.driver.arm())
            toggles.append(self.driver.active)

        with mock.patch.object(native, "QCoreApplication") as app:
            self.assertTrue(key.bind(toggle))
            msg = native.wintypes.MSG()
            msg.message = native.win32con.WM_HOTKEY
            msg.wParam = native.ID
            msg.lParam = native.TOGGLE << 16
            for _ in range(4):
                self.assertTrue(key.nativeEventFilter(None, ctypes.addressof(msg))[0])
            self.assertEqual(toggles, [True, False, True, False])
            msg.wParam += 1
            self.assertFalse(key.nativeEventFilter(None, ctypes.addressof(msg))[0])
            self.user.RegisterHotKey.assert_called_once_with(
                None, native.ID, native.MOD_NOREPEAT, native.win32con.VK_F8
            )
            self.user.UnregisterHotKey.assert_not_called()
            app.instance.return_value.installNativeEventFilter.assert_called_once()
            key.close()
            key.close()
            self.user.UnregisterHotKey.assert_called_once()
            app.instance.return_value.removeNativeEventFilter.assert_called_once()

    def test_negative_monitor_and_pressed_pair(self):
        self.assertTrue(self.driver.aim(self.rect, self.pt))
        self.api.SetCursorPos.assert_called_once_with(self.xy)
        self.assertTrue(self.driver.click(self.rect, self.pt))
        self.assertEqual(self.flags, [(0, 2), (0, 4)])
        self.os_api["time"].sleep.assert_called_once_with(0.050)

    def test_slow_return_button_keeps_the_same_final_pointer_checks(self):
        self.assertTrue(self.driver.aim(self.rect, self.pt))
        self.assertTrue(self.driver.click_resume(self.rect, self.pt))
        self.os_api["time"].sleep.assert_called_once_with(0.180)
        self.gui.GetForegroundWindow.return_value = 222
        self.assertFalse(self.driver.click_resume(self.rect, self.pt))
        self.assertEqual(self.flags, [(0, 2), (0, 4)])

    def test_release_fallback_even_when_send_raises(self):
        self.user.SendInput.side_effect = [1, OSError("up failed")]
        with self.assertRaises(OSError):
            native.press(0)
        self.api.mouse_event.assert_called_once_with(4, 0, 0, 0, 0)

    def test_delayed_cursor_position_and_last_moment_movement(self):
        self.api.GetCursorPos.return_value = (-1540, 412)
        self.assertTrue(self.driver.aim(self.rect, self.pt))
        self.assertFalse(self.driver.arrived(self.rect, self.pt))
        self.api.GetCursorPos.return_value = self.xy
        self.assertTrue(self.driver.arrived(self.rect, self.pt))
        self.api.GetCursorPos.return_value = (-1500, 666)
        self.assertFalse(self.driver.click(self.rect, self.pt))
        self.api.SetCursorPos.assert_called_once_with(self.xy)
        self.assertFalse(self.flags)

    def test_only_stationary_restored_cursor_away_from_hand(self):
        self.assertFalse(self.driver.clear_of_hand(self.rect))
        self.driver.restored = self.rect, self.xy
        self.assertTrue(self.driver.clear_of_hand(self.rect))
        self.api.GetCursorPos.return_value = (-1499, 665)
        self.assertFalse(self.driver.clear_of_hand(self.rect))
        self.api.GetCursorPos.return_value = self.xy
        self.assertFalse(self.driver.clear_of_hand(self.rect))
        over = (-850, 843)
        self.api.GetCursorPos.return_value = over
        self.driver.restored = self.rect, over
        self.assertFalse(self.driver.clear_of_hand(self.rect))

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
