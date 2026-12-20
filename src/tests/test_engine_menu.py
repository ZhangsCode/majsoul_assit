"""Exercise the actual panel, scheduler and engine switch on offscreen Qt."""

import os
import threading
import time
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt5.QtWidgets import QApplication

from core.contracts import Analysis
from core.pipeline import Pipeline
from decision.check import SAMPLES
from decision.engine import JsonEngine, menu_configs, saved_engine, remember_engine
from decision.jianyang import installed
from decision import mortal
from desktop.session import Session
from overlay import bind_engines
from presentation.panel import Panel
from test_pipeline import MockEngine, MockReader, observation
from test_session import StubController


class TestMenu(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.configs = menu_configs()
        self.panel = Panel(
            "日麻规则", engines={k: v.label for k, v in self.configs.items()}, selected="rules"
        )
        self.addCleanup(self.panel.close)
        self.panel.markers.present = lambda *args: None
        self.reader = MockReader(observation(SAMPLES["普通舍牌"]))
        self.old = MockEngine({"ok": True, "action": "打", "tile": "1p", "index": 13})
        self.pipeline = Pipeline(self.reader, self.old)
        self.ctrl = StubController()
        self.held = []
        self.ctrl.hold = lambda note, context_lost: self.held.append(note)
        self.rect = None
        self.s = Session(self.pipeline, self.panel, player=self.ctrl, locate=lambda: self.rect)
        self.addCleanup(self.s.close)
        self.panel.pauseChanged.connect(self.s.set_paused)
        self.save = patch("decision.engine.remember_engine").start()
        self.addCleanup(patch.stopall)

    def drain(self):
        until = time.monotonic() + 18
        while (self.s.switching or self.s.pending) and time.monotonic() < until:
            self.app.processEvents()
            time.sleep(0.002)
        self.assertFalse(self.s.switching or self.s.pending)

    def choose(self, name):
        self.panel.engine.activated[int].emit(self.panel.engine.findData(name))

    def test_menu_switches_real_process_and_persists_only_explicit_choice(self):
        self.assertEqual(set(self.configs), {"rules", "kobalab", "jianyang", "mortal", "akagi"})
        bind_engines(self.panel, self.s, self.configs, "kobalab")
        self.drain()
        self.save.assert_not_called()
        self.assertTrue(self.old.closed)
        k = self.pipeline.engine
        self.assertIsInstance(k, JsonEngine)
        self.assertEqual(k.decide(SAMPLES["普通舍牌"])["strategy"], "Kobalab 牌效")
        self.assertEqual(k.decide(SAMPLES["鸣牌选择"])["strategy"], "日麻规则")
        self.assertEqual(self.panel.current_key, "kobalab")
        self.choose("rules")
        self.drain()
        self.assertIsNone(k.transport.proc)
        self.assertEqual(self.panel.current_key, "rules")
        self.save.assert_called_once_with("rules")

    @unittest.skipUnless(mortal.installed(), "Optional Mortal files not installed")
    def test_local_mortal_menu_and_fallback(self):
        from test_mortal import draw

        bind_engines(self.panel, self.s, self.configs, "rules")
        self.choose("mortal")
        self.drain()
        self.assertEqual(self.panel.current_key, "mortal")
        self.save.assert_called_once_with("mortal")
        engine = self.pipeline.engine
        b = draw(actions=("立直", "过"))
        result = engine.decide(b)
        self.panel.present((1, 0, 0, 1600, 900), Analysis(observation(b), result))
        self.assertIn("Mortal 本地", self.panel.origin.text())
        b = SAMPLES["普通舍牌"]
        result = engine.decide(b)
        self.panel.present((1, 0, 0, 1600, 900), Analysis(observation(b), result))
        self.assertIn("日麻规则", self.panel.origin.text())
        self.assertIn("逐巡", self.panel.origin.text())
        self.assertFalse(self.ctrl.active)

    def test_missing_mortal_install_hint(self):
        with patch("decision.mortal.installed", return_value=False):
            bind_engines(self.panel, self.s, self.configs, "mortal")
            self.assertIn("安装Mortal.cmd", self.panel.note.text())
            self.assertIs(self.pipeline.engine, self.old)
            self.save.assert_not_called()

    def test_cloud_missing_credentials_or_user_cancel_keeps_active_local(self):
        bind_engines(self.panel, self.s, self.configs, "rules")
        with patch("decision.mortal.cloud.Account.read", side_effect=ValueError):
            self.choose("akagi")
        self.assertIn("配置云端.cmd", self.panel.note.text())
        self.assertIs(self.pipeline.engine, self.old)
        with patch("decision.mortal.cloud.Account.read"), patch.object(
            self.panel, "confirm_cloud", return_value=False
        ):
            self.choose("akagi")
        self.assertIn("取消", self.panel.note.text())
        self.assertIs(self.pipeline.engine, self.old)
        self.save.assert_not_called()
        self.assertFalse(self.s.switching)

    def test_cloud_is_not_a_startup_preference(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "prefs"
            remember_engine("mortal", path)
            remember_engine("akagi", path)
            self.assertEqual(saved_engine(path), "mortal")
            path.write_text('{"active":"akagi"}', "utf8")
            self.assertIsNone(saved_engine(path))

    @unittest.skipUnless(installed(), "Optional offline JianYangAI assets not installed")
    def test_jianyang_ui_warmup_choice_and_shutdown(self):
        bind_engines(self.panel, self.s, self.configs, "rules")
        self.choose("jianyang")
        self.drain()
        self.assertEqual(self.panel.current_key, "jianyang")
        self.assertTrue(self.old.closed)
        self.save.assert_called_once_with("jianyang")
        model = self.pipeline.engine
        proc = model.transport.proc
        self.assertIsNone(proc.poll())
        reply = model.decide(SAMPLES["普通舍牌"])
        self.assertTrue(reply["ok"])
        self.assertEqual(reply["strategy"], "JianYangAI")
        self.panel.present((1, 0, 0, 1600, 900), Analysis(self.reader.observation, reply))
        self.assertIn("JianYangAI", self.panel.origin.text())
        self.choose("rules")
        self.drain()
        self.assertIsNotNone(proc.poll())
        self.assertIsNone(model.transport.proc)
        self.assertEqual(self.panel.current_key, "rules")
        self.assertFalse(self.ctrl.active)
        self.assertFalse(self.ctrl.events)
        self.assertEqual(
            self.pipeline.engine.decide(SAMPLES["普通舍牌"])["strategy"], "日麻规则"
        )

    def test_switch_loading_drops_outstanding_suggestion_and_retains_f8(self):
        from concurrent.futures import Future

        self.s.set_automatic(True)
        self.rect = (1, 0, 0, 1600, 900)
        self.s.review()
        before = self.s.epoch
        old_result = Future()
        old_result.set_result(Analysis(self.reader.observation, self.old.answer))
        gate = threading.Event()
        self.addCleanup(gate.set)
        model = MockEngine({})
        model.prepare = lambda: gate.wait(4)
        self.s.engineChanged.connect(self.panel.switched)
        self.panel.loading("jianyang")
        self.s.switch_engine("jianyang", model)
        other = MockEngine({})
        self.s.switch_engine("rules", other)
        self.assertTrue(other.closed)
        self.assertFalse(self.panel.engine.isEnabled())
        self.assertTrue(self.s.switching)
        self.assertIn("切换决策引擎", self.held)
        self.assertIn("切换", self.panel.title.text())
        self.s.finish((before, self.s.clock(), self.rect, old_result, None))
        self.assertFalse(self.ctrl.events)
        self.assertFalse(self.panel.markers.item)
        self.s.sample()
        self.assertFalse(self.s.pending)
        self.panel.toggle.click()
        gate.set()
        self.drain()
        self.assertTrue(self.panel.engine.isEnabled())
        self.assertEqual(self.panel.current_key, "jianyang")
        self.assertTrue(self.ctrl.active)
        self.assertEqual(self.panel.title.text(), "已暂停")
        self.assertIs(self.pipeline.engine, model)
        self.assertFalse(self.s.retry.isActive())

    def test_failed_warmup_keeps_previous_engine_and_preference(self):
        bind_engines(self.panel, self.s, self.configs, "rules")
        broken = MockEngine({})

        def fail():
            raise ValueError("invalid assets")

        broken.prepare = fail
        self.panel.loading("kobalab")
        self.s.switch_engine("kobalab", broken)
        self.drain()
        self.assertTrue(broken.closed)
        self.assertIs(self.pipeline.engine, self.old)
        self.assertEqual(self.panel.engine.currentData(), "rules")
        self.assertIn("失败", self.panel.title.text())
        self.assertFalse(self.old.closed)
        self.save.assert_not_called()

    def test_missing_model_has_local_install_message_and_no_download(self):
        with patch("decision.jianyang.installed", return_value=False):
            bind_engines(self.panel, self.s, self.configs, "jianyang")
            self.assertIn("安装JianYangAI.cmd", self.panel.note.text())
            self.assertFalse(self.s.switching)
            self.assertEqual(self.panel.engine.currentData(), "rules")
            self.assertTrue(self.panel.engine.isEnabled())
            self.assertIs(self.pipeline.engine, self.old)
            self.save.assert_not_called()

    def test_same_window_can_resume_history_but_new_handle_resets(self):
        pauses = []
        self.reader.interrupt = lambda: pauses.append(1)
        for rect in [
            (101, 0, 0, 800, 480),
            None,
            (101, 80, 0, 800, 480),
            None,
            (202, 0, 0, 800, 480),
        ]:
            self.rect = rect
            self.s.review()
        self.s.executor.submit(lambda: None).result(2)
        self.assertEqual(len(pauses), 4)
        self.assertEqual(self.reader.resets, 1)

    def test_preferences_never_include_actions_or_an_executable(self):
        with TemporaryDirectory() as tmp:
            file = Path(tmp) / "prefs" / "engine.local.json"
            self.assertIsNone(saved_engine(file))
            remember_engine("jianyang", file)
            self.assertEqual(saved_engine(file), "jianyang")
            self.assertEqual(file.read_text("utf8"), '{"active": "jianyang"}')
            file.write_text("bad data", encoding="utf8")
            self.assertIsNone(saved_engine(file))

    def test_score_card_and_prediction_tooltip_label_stale_advice(self):
        self.panel.show()
        r = {
            **self.old.answer,
            "indices": [13],
            "strategy": "JianYangAI",
            "predictions": {"1": ["2p", "3p", "4p"], "3": ["2z"]},
        }
        self.panel.present((1, 0, 0, 1600, 900), Analysis(self.reader.observation, r))
        self.app.processEvents()
        self.assertIn("东一局", self.panel.score_header.text())
        self.assertIn("自风南", self.panel.score_header.text())
        self.assertIn("自家 25,000", self.panel.scores.text())
        self.assertNotIn("四筒", self.panel.forecast.text())
        self.assertIn("四筒", self.panel.forecast.toolTip())
        self.assertTrue(self.panel.forecast.isVisible())
        self.panel.status("已暂停", "等待")
        self.assertIn("上次预测", self.panel.forecast.text())
        self.assertIn("四筒", self.panel.forecast.toolTip())
        self.assertIn("JianYangAI", self.panel.when.text())
        self.assertIn("上次", self.panel.score_header.text())
