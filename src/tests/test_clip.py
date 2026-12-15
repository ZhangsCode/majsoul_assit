"""The short recording is scoped to one foreground view and one fresh analysis."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import numpy as np
from PyQt5.QtWidgets import QApplication

from desktop.clip import RecentFrames
from desktop.session import Session
from core.contracts import Analysis, Observation
from core.pipeline import Pipeline
from recognition.clip import _same_face, clear_glints
from test_session import StubPipeline, StubView, StubController


def card():
    frame = np.full((400, 720, 3), 83, np.uint8)
    rect = (150, 326, 35, 56)
    face = frame[326:382, 150:185]
    face[:] = 218
    face[8:47, 13:19] = (46, 42, 139)
    face[14:32, 5:29] = (46, 42, 139)
    face[18:27, 8:26] = 218
    yy, xx = np.indices(face.shape[:2])
    glow = np.clip(1 - abs(xx + 0.46 * yy - 26) / 8, 0, 1)
    lit = frame.copy()
    lit[326:382, 150:185] = np.clip(face + glow[:, :, None] * 144, 0, 255)
    return frame, lit, rect


class TestClip(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_redraw_and_scene_boundaries(self):
        clear, lit, rect = card()

        def restore(*history):
            return clear_glints(lit, history, [], [rect], 400, 0)

        self.assertIs(restore(), lit)
        self.assertIs(restore(lit), lit)
        original = lit.copy()
        self.assertTrue(np.array_equal(restore(lit, clear), clear))
        self.assertTrue(np.array_equal(original, lit))
        for area in (
            np.s_[130:155, 340:377],
            np.s_[254:296, 345:425],
            np.s_[6:40, 12:38],
            np.s_[347:389, 480:517],
        ):
            other = clear.copy()
            other[area] = 249
            self.assertIs(restore(other, clear), lit)
        self.assertIs(restore(clear[:300], clear), lit)
        swapped = clear.copy()
        swapped[333:376, 157:166] = 0
        self.assertIs(restore(swapped), lit)
        self.assertIs(restore(np.roll(clear, 12, axis=0)), lit)
        self.assertFalse(_same_face(np.full_like(clear, 255), clear))

    def test_time_memory_and_snapshot(self):
        clip = RecentFrames()
        clip.max_bytes = 2 * 12 * 10 * 3
        for i in range(8):
            clip.push(1 + i / 8, np.full((12, 10, 3), i, np.uint8))
        snapshot = clip.recent(2)
        self.assertEqual([f[0, 0, 0] for f in snapshot], [7, 6])
        self.assertEqual(clip.recent(2.875), ())
        clip.push(4, snapshot[0])
        self.assertFalse(clip.recent(3.5))
        clip.push(5, snapshot[0])
        clip.push(5.15, snapshot[0][:2])
        self.assertEqual(len(clip.recent(5.3)), 1)
        clip.push(5.4, np.zeros((100, 100, 3), np.uint8))
        self.assertFalse(clip.recent(5.5))

    def test_pause_focus_and_original_dispatch(self):
        now = [1.0]
        rect = [(11, 0, 0, 720, 400)]
        clear, lit, _ = card()
        grabs = []
        calls = []

        class TestPipe(StubPipeline):
            def process_clip(self, frame, stamp, history):
                calls.append((frame, stamp, history))
                return Analysis(Observation(), {"ok": False})

        class Player(StubController):
            def review(self, rect):
                pass

            def process(self, rect, result, stamp, frame):
                self.events.append(frame)
                return result

            def hold(self, *args, **kwargs):
                pass

        def grab(r):
            grabs.append(r)
            return clear if len(grabs) == 1 else lit

        player = Player()
        station = Session(
            TestPipe(),
            StubView(),
            player=player,
            locate=lambda: rect[0],
            grab=grab,
            clock=lambda: now[0],
        )
        self.addCleanup(station.close)
        station.review()
        station.set_recording(True)
        station.set_automatic(True)
        station.capture_extra()
        self.assertFalse(calls)
        now[0] += 0.23
        station.sample()
        station.executor.submit(lambda: None).result(timeout=3)
        self.app.processEvents()
        self.assertEqual(len(calls), 1)
        self.assertIs(calls[0][2][0], clear)
        self.assertIs(calls[0][0], lit)
        self.assertIs(player.events[0], lit)
        rect[0] = None
        station.review()
        self.assertFalse(station.clip.frames)
        rect[0] = (12, 0, 0, 720, 400)
        station.review()
        now[0] += 0.2
        station.capture_extra()
        self.assertTrue(station.clip.frames)
        station.set_paused(True)
        self.assertFalse(station.clip.frames)
        station.capture_extra()
        self.assertEqual(len(grabs), 3)
        station.set_paused(False)
        station.set_recording(False)
        station.capture_extra()
        self.assertEqual(len(grabs), 3)
        self.assertTrue(player.active)
        self.assertFalse(station.record.isActive())

    def test_replacement_reader_and_engine_get_one_observation(self):
        calls = []

        class Legacy:
            def read(self, frame, stamp):
                calls.append(stamp)
                return Observation(status="等待")

        pipe = Pipeline(Legacy(), None)
        clear, lit, _ = card()
        self.assertFalse(pipe.process_clip(lit, 1.2, (clear, clear)).reply["ok"])
        self.assertEqual(calls, [1.2])
