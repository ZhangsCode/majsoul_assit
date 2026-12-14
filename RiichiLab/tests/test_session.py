"""Exercise the real scheduler with injected frames. No live window is sampled."""

import os
import time
import unittest
from concurrent.futures import Future

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from desktop.session import Session
from presentation.panel import Panel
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
            StubPipeline(), self.view, locate=lambda: self.rect, grab=grab, clock=lambda: self.now
        )
        self.addCleanup(self.s.close)

    def drain(self):
        until = time.monotonic() + 2
        while self.s.pending and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertFalse(self.s.pending)

    def test_gui_has_only_desktop_controls(self):
        p = Panel("听风规则")
        self.assertFalse(p.findChildren(QComboBox))
        self.assertEqual([b.text() for b in p.findChildren(QPushButton)], ["暂停提示", "退出"])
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
