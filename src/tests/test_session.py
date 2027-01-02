"""Exercise the real scheduler with injected frames. No live window is sampled."""

import os
import time
import unittest
from concurrent.futures import Future
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from desktop.capture import WindowCovered
from desktop.session import Session
from core.contracts import Analysis, Board, Observation, Settlement
from recognition.settlement import OFFLINE, RESUME, RETURN_TO_TABLE
from presentation.panel import Panel
from PyQt5.QtCore import QObject, pyqtSignal
from PyQt5.QtWidgets import QApplication, QComboBox, QPushButton


class StubView:
    def __init__(self):
        self.items = []
        self.visible = False

    def present(self, rect, result):
        self.items.append(result)
        self.visible = True

    def clear(self):
        self.visible = False

    def status(self, title, note):
        self.clear()


class StubPipeline:
    closed = False

    def reset(self):
        pass

    def process(self, frame, stamp):
        return stamp

    def close(self):
        self.closed = True


class StubController(QObject):
    """Drop-in controller. No native driver or pointer is constructed."""

    changed = pyqtSignal(bool, str)
    clicked = pyqtSignal(str, object)

    def __init__(self):
        super().__init__()
        self.active = self.busy = False
        self.events = []

    def arm(self):
        self.active = True
        self.changed.emit(True, "ready")

    def stop(self, reason=""):
        self.active = self.busy = False
        self.changed.emit(False, reason)

    def review(self, rect):
        if self.active and rect is None:
            self.stop("window lost")

    def process(self, rect, result, stamp, frame):
        self.events.append((rect, stamp, frame.shape))
        return result


class TestSession(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.now = 4.0
        self.rect = (456, 0, 10, 960, 540)
        self.grabs = []
        self.view = StubView()

        def grab(rect):
            self.grabs.append(rect)
            return np.full((540, 960, 3), 180, np.uint8)

        self.s = Session(
            StubPipeline(),
            self.view,
            locate=lambda: self.rect,
            grab=grab,
            clock=lambda: self.now,
        )
        self.addCleanup(self.s.close)

    def drain(self):
        until = time.monotonic() + 2
        while self.s.pending and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertFalse(self.s.pending)

    def test_swap_controller_without_changing_pipeline_or_view(self):
        player = StubController()
        station = Session(
            StubPipeline(),
            self.view,
            player=player,
            locate=lambda: self.rect,
            grab=self.s.grab,
            clock=lambda: self.now,
        )
        self.addCleanup(station.close)
        station.review()
        station.set_automatic(True)
        self.assertTrue(player.active)
        result = Future()
        result.set_result("checked analysis")
        pic = station.grab(self.rect)
        station.finish((station.epoch, self.now, self.rect, result, pic))
        self.assertEqual(player.events, [(self.rect, self.now, pic.shape)])
        self.assertEqual(self.view.items[-1], "checked analysis")
        self.rect = None
        station.review()
        self.assertFalse(player.active)
        self.assertFalse(self.view.visible)

    def test_gui_has_only_desktop_controls(self):
        p = Panel("日麻规则")
        self.assertEqual(p.windowTitle(), "majsoul_assit · 雀魂提示")
        self.assertEqual(p.markers.windowTitle(), "majsoul_assit · 牌面标记")
        self.assertEqual(p.findChildren(QComboBox), [p.engine])
        self.assertEqual(p.engine.accessibleName(), "决策引擎")
        self.assertEqual(p.engine.currentText(), "日麻规则")
        self.assertEqual(
            [b.text() for b in p.findChildren(QPushButton)], ["暂停提示", "回放目录", "退出"]
        )
        p.pauseChanged.connect(self.s.set_paused)
        p.toggle.click()
        self.assertFalse(self.s.running)
        p.toggle.click()
        self.assertTrue(self.s.running)
        p.close()

    def test_background_pause_and_single_flight(self):
        self.s.sample()
        self.s.sample()
        self.drain()
        self.assertEqual(len(self.grabs), 1)
        self.assertTrue(self.view.visible)
        self.rect = None
        self.s.review()
        self.s.sample()
        self.assertFalse(self.view.visible)
        self.s.set_paused(True)
        self.rect = (789, 0, 0, 960, 540)
        self.s.sample()
        self.assertEqual(len(self.grabs), 1)
        self.s.set_paused(False)
        self.s.sample()
        self.drain()
        self.assertEqual(len(self.grabs), 2)
        self.now += 1.5
        self.s.review()
        self.assertFalse(self.view.visible)
        self.s.close()
        self.assertTrue(self.s.pipeline.closed)

    def test_focus_recovery_is_armed_only_and_drops_pending_work(self):
        from desktop.autoplay import Autoplay

        desktop = [None]
        calls = []
        pointer = Mock()
        player = Autoplay(pointer, locate=lambda: desktop[0])
        station = Session(
            StubPipeline(),
            self.view,
            player=player,
            locate=lambda: desktop[0],
            refocus=calls.append,
            grab=self.s.grab,
            clock=lambda: self.now,
        )
        self.addCleanup(station.close)
        station.review()
        self.assertFalse(calls)
        station.toggle_automatic()
        self.assertEqual(calls, [None])
        desktop[0] = self.rect
        station.review()
        old = station.epoch
        player.request = object()
        desktop[0] = None
        station.review()
        self.assertFalse(player.busy)
        self.now += 2.95
        station.sample()
        self.assertEqual(calls, [None])
        self.now += 0.1
        station.sample()
        station.review()
        self.assertEqual(calls, [None, self.rect[0]])
        self.assertFalse(self.grabs)
        self.now += 3.1
        station.review()
        self.assertEqual(calls, [None, self.rect[0], self.rect[0]])
        desktop[0] = self.rect
        station.review()
        f = Future()
        f.set_result("old")
        station.finish((old, self.now, self.rect, f))
        self.assertFalse(self.view.items)
        pointer.click.assert_not_called()
        desktop[0] = None
        station.review()
        station.set_paused(True)
        self.now += 6
        station.review()
        station.set_paused(False)
        station.toggle_automatic()
        self.now += 6
        station.review()
        self.assertEqual(len(calls), 3)

    def test_cover_vetoes_inflight_analysis_and_never_becomes_a_history_frame(self):
        self.s.review()
        self.s.set_recording(True)
        self.s.capture_extra()
        self.assertTrue(self.s.clip.frames)
        epoch = self.s.epoch
        original = self.s.grab
        self.now += 1
        self.s.grab = Mock(side_effect=WindowCovered)
        self.s.capture_extra()
        self.assertTrue(self.s.covered)
        self.assertGreater(self.s.epoch, epoch)
        self.assertFalse(self.s.clip.frames)
        f = Future()
        f.set_result("expired")
        self.s.finish((epoch, self.now, self.rect, f))
        self.s.sample()
        self.assertFalse(self.s.pending or self.view.items)
        self.s.grab = original
        self.s.sample()
        self.drain()
        self.assertFalse(self.s.covered)
        self.assertEqual(self.view.items, [self.now])

    def test_focus_recovery_clears_hidden_window_on_return_pause_or_f8(self):
        recover = self.s.refocus = Mock()
        self.s.player = StubController()
        self.s.player.hold = Mock()
        self.s.set_automatic(True)
        for reset in (self.s.review, lambda: self.s.set_paused(True), self.s.toggle_automatic):
            self.s._review_focus(None)
            self.now += 3.1
            self.s._review_focus(None)
            recover.reset.reset_mock()
            reset()
            recover.reset.assert_called_once()
            if not self.s.running:
                self.s.set_paused(False)

    def test_offline_survives_focus_change_until_a_new_table_is_visible(self):
        self.s.review()
        player = StubController()
        player.hold = lambda *args, **kwargs: None
        self.s.player = player
        self.s.set_automatic(True)

        def finish(obs):
            f = Future()
            f.set_result(Analysis(obs, {"ok": False}))
            self.s.finish((self.s.epoch, self.now, self.rect, f, self.s.grab(self.rect)))

        finish(Observation(status=OFFLINE, settlement=Settlement(OFFLINE, (1, 2))))
        self.s.invalidate()
        finish(Observation(settlement=Settlement("结算确认", (3, 4))))
        finish(Observation(settlement=Settlement(RESUME, (3, 4))))
        finish(Observation(status="等待清晰牌桌"))
        finish(Observation(Board("123456789m1234p")))
        self.assertTrue(self.s.offline and player.active)
        self.assertEqual(len(player.events), 1)
        self.assertEqual(self.view.items[-1].observation.status, RETURN_TO_TABLE)
        finish(
            Observation(
                Board("123456789m1234p", seat="W", round="E", hand_number=1, remaining=68)
            )
        )
        self.assertFalse(self.s.offline)
        self.assertEqual(len(player.events), 2)

    def test_late_results_cannot_reappear(self):
        self.s.review()
        old = self.s.epoch
        self.s.invalidate()
        f = Future()
        f.set_result("late")
        self.s.finish((old, self.now, self.rect, f))
        self.s.finish((self.s.epoch, self.now - 2, self.rect, f))
        self.s.finish((self.s.epoch, self.now, (100, 0, 0, 640, 400), f))
        self.assertFalse(self.view.items)

    def test_missed_pulse_resamples_and_switch_cancels(self):
        self.s.review()
        f = Future()
        b = Board("235567m444p2347s", actions=("吃", "过"))
        f.set_result(Analysis(Observation(b), {"ok": False, "message": "没看清谁刚出了牌"}))
        self.s.finish((self.s.epoch, self.now, self.rect, f))
        self.assertTrue(self.s.retry.isActive())
        self.assertLess(self.s.retry.interval(), 300)
        self.rect = None
        self.s.review()
        self.assertFalse(self.s.retry.isActive())

    def test_unresolved_opening_or_partial_menu_uses_fast_retry(self):
        self.s.review()
        for b, status in (
            (Board("1459m1349p6s24675z", actions=("流局", "过")), ""),
            (Board("2344456m234p457s"), "操作待确认"),
        ):
            f = Future()
            f.set_result(Analysis(Observation(b, status=status), {"ok": False}))
            self.s.finish((self.s.epoch, self.now, self.rect, f))
            self.assertTrue(self.s.retry.isActive())
            self.assertLess(self.s.retry.interval(), 300)
            self.s.retry.stop()

    def test_modal_cancels_legacy_controller_without_hold(self):
        player = StubController()
        self.s.player = player
        self.s.review()
        self.s.set_automatic(True)
        f = Future()
        f.set_result(Analysis(Observation(status="blocked", modal=True), {"ok": False}))
        self.s.finish((self.s.epoch, self.now, self.rect, f, self.s.grab(self.rect)))
        self.assertFalse(player.active)
        self.assertFalse(player.events)

    def test_mode_survives_modal_stale_frame_black_screen_and_failed_analysis(self):
        player = StubController()
        held = []
        player.hold = lambda why, context_lost: held.append((why, context_lost))
        self.s.player = player
        self.s.review()
        self.s.set_automatic(True)
        f = Future()
        f.set_result(Analysis(Observation(status="blocked", modal=True), {"ok": False}))
        pic = self.s.grab(self.rect)
        self.s.finish((self.s.epoch, self.now, self.rect, f, pic))
        self.s.finish((self.s.epoch, self.now - 3, self.rect, f, pic))
        f = Future()
        f.set_exception(ValueError())
        self.s.finish((self.s.epoch, self.now, self.rect, f, pic))
        self.s.grab = lambda r: np.zeros_like(pic)
        self.s.sample()
        self.assertEqual(len(held), 4)
        self.assertTrue(all(lost for _, lost in held))
        self.assertTrue(player.active)
        self.assertFalse(player.events)
        f = Future()
        f.set_result("recovered")
        self.s.finish((self.s.epoch, self.now, self.rect, f, pic))
        self.assertEqual(len(player.events), 1)
        self.s.close()
        self.assertFalse(player.active)
