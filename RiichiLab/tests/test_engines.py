"""Tests against real child processes, with no screen access or network."""

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from core.contracts import Board, Issue
from core.validation import normalize_reply
from decision.check import SAMPLES
from decision.engine import ROOT, EngineConfig, JsonEngine, load_config


class TestEngines(unittest.TestCase):
    def engine(self, config):
        engine = JsonEngine(config)
        self.addCleanup(engine.close)
        return engine

    def test_both_profiles_real_wire(self):
        for key in ("rules", "kobalab"):
            engine = self.engine(load_config(key))
            for board, expected in zip(SAMPLES.values(), ("打", "立直", "过")):
                with self.subTest(key=key, expected=expected):
                    reply = normalize_reply(board, engine.decide(board))
                    self.assertEqual(reply["action"], expected)
                    if expected == "立直":
                        self.assertEqual((reply["tile"], reply["indices"]), ("5m", [3]))
                    if expected == "过":
                        self.assertEqual(reply["source"], "对家打二万")
            self.assertEqual(engine.sequence, 3)
            self.assertIsNone(engine.transport.proc.poll())
            engine.close()
            self.assertIsNone(engine.transport.proc)

    def test_issue_not_display_text(self):
        board = replace(SAMPLES["鸣牌选择"], warnings=(Issue("river", 2, (2,)),))
        engine = self.engine(load_config("rules"))
        self.assertFalse(engine.decide(board)["ok"])
        board = replace(SAMPLES["普通舍牌"], warnings=(Issue("dora"),))
        self.assertEqual(engine.decide(board)["doraNames"], [])

    def test_fully_automatic_winds(self):
        engine = self.engine(load_config("rules"))
        hand = Board("19m19s19p1234567z5p", actions=("立直",), dora="4z")
        reply = normalize_reply(hand, engine.decide(hand))
        self.assertTrue(reply["declinedReach"])
        self.assertEqual(reply["action"], "打")
        self.assertTrue(engine.decide(replace(hand, round="E", seat="W"))["declinedReach"])

    def test_reference_python_adapter(self):
        adapter = ROOT / "examples/adapter.py"
        with TemporaryDirectory() as temp:
            file = Path(temp) / "engines.json"
            template = {"label": "独立引擎", "command": ["{python}", "-B", "-E", str(adapter)]}
            file.write_text(
                json.dumps({"active": "example", "engines": {"example": template}}), "utf8"
            )
            config = load_config(path=file)
            engine = self.engine(config)
            for board in SAMPLES.values():
                reply = normalize_reply(board, engine.decide(board))
                self.assertFalse(reply["ok"])
                self.assertIn("已连接", reply["message"])
            engine.close()

    def test_reject_improper_configuration(self):
        with self.assertRaises(ValueError):
            load_config("absent")
        with TemporaryDirectory() as path:
            file = Path(path) / "bad.json"
            for cmd in ["node test.js", [], [42]]:
                file.write_text(
                    json.dumps(
                        {"active": "test", "engines": {"test": {"label": "X", "command": cmd}}}
                    ),
                    "utf8",
                )
                with self.assertRaises(ValueError):
                    load_config(path=file)

    def fake_process(self, code, timeout=0.75):
        command = (sys.executable, "-B", "-E", "-c", "import sys,json,time\n" + code)
        return self.engine(EngineConfig("test", "测试", command, timeout, ROOT))

    def test_reject_invalid_id_version_oversize_and_stdout_noise(self):
        for line in (
            '{"version":1,"id":9,"advice":{}}',
            '{"version":2,"id":1,"advice":{}}',
            '{"version":true,"id":1,"advice":{}}',
            "[]",
            "log line",
        ):
            engine = self.fake_process("input(); print(" + repr(line) + ",flush=True)")
            with self.assertRaises(ValueError):
                engine.decide(SAMPLES["普通舍牌"])
            self.assertIsNone(engine.transport.proc)
        engine = self.fake_process("input(); print('X'*70000,flush=True)")
        with self.assertRaises(ValueError):
            engine.decide(SAMPLES["普通舍牌"])

    def test_timeout_restarts_worker_on_next_frame(self):
        engine = self.fake_process(
            """for line in sys.stdin:
    q=json.loads(line)
    if q['id']==1: time.sleep(2)
    print(json.dumps({'version':1,'id':q['id'],'advice':{'ok':False,'message':'ready'}}),flush=True)""",
            0.25,
        )
        with self.assertRaises(TimeoutError):
            engine.decide(SAMPLES["普通舍牌"])
        self.assertIsNone(engine.transport.proc)
        engine.config = replace(engine.config, timeout=1.0)
        self.assertEqual(engine.decide(SAMPLES["普通舍牌"])["message"], "ready")
