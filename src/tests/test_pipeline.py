import unittest
from dataclasses import replace

import numpy as np
from core.contracts import Analysis, Board, Discard, Issue, Layout, Observation, unpack
from core.pipeline import Pipeline
from core.validation import KuikaeError, check_kuikae, normalize_reply, validate_observation
from decision.check import SAMPLES
from presentation.text import caption, view_data, winds
from recognition.tracking import Timeline, valid_source


def observation(board):
    layout = Layout(
        tuple((i * 30, 100, 28, 44) for i in range(len(unpack(board.hand)))),
        {a: (i * 50 + 40, 70, 20) for i, a in enumerate(board.actions)},
    )
    return Observation(board, layout)


class MockReader:
    def __init__(self, obs):
        self.observation = obs
        self.closed = False
        self.resets = 0

    def read(self, frame, stamp):
        return self.observation

    def reset(self):
        self.resets += 1

    def close(self):
        self.closed = True


class MockEngine:
    def __init__(self, answer):
        self.answer = answer
        self.inputs = []
        self.closed = False

    def decide(self, board):
        self.inputs.append(board)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def close(self):
        self.closed = True


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.board = SAMPLES["普通舍牌"]
        self.reader = MockReader(observation(self.board))
        self.good = {"ok": True, "action": "打", "tile": "1p", "index": 13}
        self.engine = MockEngine(self.good)
        self.pipe = Pipeline(self.reader, self.engine)
        self.addCleanup(self.pipe.close)

    def process(self):
        return self.pipe.process(np.zeros((160, 500, 3), np.uint8), 3.0)

    def test_swap_without_ui_or_images(self):
        self.engine.answer = dict(
            self.good, boxes="untrusted", marks="untrusted", name="错误", round="N"
        )
        result = self.process()
        self.assertEqual(self.engine.inputs, [self.board])
        self.assertNotIn("boxes", self.board.to_wire())
        self.assertNotIn("marks", self.board.to_wire())
        item = view_data(result)
        self.assertEqual(item["boxes"], self.reader.observation.layout.boxes)
        self.assertEqual(item["round"], "E")
        self.assertEqual(caption(item), "打 一筒")
        self.assertEqual(item["indices"], [13])
        self.assertEqual(item["marks"], {})

    def test_skip_uncertain_reading(self):
        self.reader.observation = Observation(status="没看清谁刚出了牌")
        self.assertFalse(self.process().reply["ok"])
        self.assertEqual(self.engine.inputs, [])

    def test_mismatched_layout_fails_closed(self):
        self.reader.observation = Observation(self.board, Layout())
        self.assertFalse(self.process().reply["ok"])
        self.assertEqual(self.reader.resets, 1)
        self.assertEqual(self.engine.inputs, [])

    def test_timeout_and_recovery(self):
        self.engine.answer = TimeoutError()
        self.assertIn("超时", self.process().reply["message"])
        self.engine.answer = self.good
        self.assertTrue(self.process().reply["ok"])
        self.pipe.close()
        self.assertTrue(self.reader.closed and self.engine.closed)

    def test_illegal_replies_never_draw(self):
        for changes in (
            {"index": -1},
            {"index": 14},
            {"index": True},
            {"tile": "0p"},
            {"indices": [13, 13]},
            {"safeIndex": -1},
            {"action": "立直"},
            {"action": "等待"},
            {"shanten": 1},
            {"doraNames": ["北"]},
            {"reason": "X\nY"},
            {"ok": 1},
            {"action": "不存在"},
            {"index": 0, "tile": "1p"},
        ):
            with self.subTest(changes=changes):
                self.engine.answer = {**self.good, **changes}
                self.assertFalse(self.process().reply["ok"])

    def test_red_five_is_distinct(self):
        red = replace(self.board, hand=self.board.hand[:-2] + "0p")
        with self.assertRaises(ValueError):
            normalize_reply(red, dict(self.good, tile="5p"))
        self.assertTrue(normalize_reply(red, dict(self.good, tile="0p"))["ok"])

    def test_chi_and_kuikae(self):
        board = Board(
            "235567m444p2347s",
            actions=("吃", "过"),
            rivers=("", "", "", "4m"),
            last=Discard(3, "4m"),
        )
        answer = {"ok": True, "action": "吃", "indices": [0, 1], "followTile": "7s"}
        self.assertTrue(normalize_reply(board, answer)["ok"])
        item = view_data(Analysis(observation(board), normalize_reply(board, answer)))
        self.assertEqual(item["source"], "上家打四万")
        for changes in (
            {"indices": [1, 1]},
            {"indices": [1, 6]},
            {"followTile": "2m"},
            {"followTile": "1m"},
        ):
            with self.assertRaises(ValueError):
                normalize_reply(board, {**answer, **changes})
        with self.assertRaises(ValueError):
            normalize_reply(replace(board, last=Discard(1, "4m")), answer)
        with self.assertRaises(ValueError):
            normalize_reply(
                replace(board, hand="235567m444p234s1m"), dict(answer, followTile="1m")
            )

    def test_kuikae_is_symmetric_and_does_not_cross_suits(self):
        for taken, used, blocked, allowed in (
            ("5m", ("3m", "4m"), ("0m", "5m", "2m"), ("2s", "6m")),
            ("0p", ("7p", "6p"), ("0p", "5p", "8p"), ("8m", "9p")),
            ("7s", ("0s", "6s"), ("4s", "7s"), ("8s", "4m")),
            ("4s", ("3s", "0s"), ("4s",), ("1s", "7s")),
            ("1z", ("1z", "1z"), ("1z",), ("1p", "4z")),
        ):
            for tile in blocked:
                with self.assertRaisesRegex(KuikaeError, "禁止食替"):
                    check_kuikae(taken, used, tile)
            for tile in allowed:
                check_kuikae(taken, used, tile)

    def test_safe_marker_requires_all_threats(self):
        board = replace(self.board, riichi=(False, True, True, False), rivers=("", "1m", "1m", ""))
        answer = dict(self.good, safeIndex=0)
        self.assertEqual(normalize_reply(board, answer)["safeIndex"], 0)
        for changed in [
            replace(board, rivers=("", "1m", "2m", "")),
            replace(board, warnings=(Issue("river", 1, (0,)),)),
        ]:
            with self.assertRaises(ValueError):
                normalize_reply(changed, answer)

    def test_river_warning_locates_a_single_visible_discard(self):
        reply = dict(self.good, strategyNote="可见牌待核")
        for indices, expected in (
            ((6,), "上家牌河第7张待核"),
            ((), "上家牌河待核"),
            ((0, 6), "上家牌河待核"),
        ):
            board = replace(
                self.board,
                rivers=("", "", "", "4z72s765z6s"),
                warnings=(Issue("river", 3, indices),),
            )
            item = view_data(Analysis(observation(board), reply))
            self.assertEqual(item["issue"], expected)
            self.assertEqual(item["strategyNote"], expected)

    def test_literal_unknown_winds_and_visibility(self):
        self.reader.observation = observation(
            replace(self.board, seat=None, round=None, hand_number=None, remaining=None)
        )
        item = view_data(self.process())
        self.assertEqual(winds(item), "？场  ·  自风？")
        self.assertEqual(item["issue"], "风位待核")
        self.assertIsNone(self.engine.inputs[0].to_wire()["seat"])
        self.assertNotIn("image", self.engine.inputs[0].to_wire())
        self.reader.observation = observation(replace(self.board, seat=None, round=None))
        self.assertEqual(winds(view_data(self.process())), "？一局  ·  自风？  ·  余 69")

    def test_invalid_board_is_not_forwarded(self):
        for board in [
            replace(self.board, seat="Z"),
            replace(self.board, riichi=(True,)),
            replace(self.board, warnings=(Issue("hand", 0),)),
            replace(self.board, warnings=(Issue("river", 0, (0,)),)),
            replace(self.board, hand="11z"),
            replace(self.board, hand="8z"),
        ]:
            with self.assertRaises(ValueError):
                validate_observation(observation(board), 500, 160)

    def test_timeline_reset_on_missing_wind_or_gap(self):
        data = SAMPLES["鸣牌选择"].to_wire()
        prior = {**data, "rivers": ["27z31p", "9m1s8m", "4p4m", "1p1s"]}
        for stamp, seat, expected in [
            (1.9, "E", {"seat": 2, "tile": "2m"}),
            (4.0, "E", None),
            (2, None, None),
        ]:
            history = Timeline()
            history.update(prior, 1)
            self.assertEqual(history.update(dict(data, seat=seat), stamp), expected)
        self.assertFalse(valid_source(unpack(data["hand"]), 2, "8m", ["碰"]))
        self.assertTrue(valid_source(unpack(data["hand"]), 2, "2m", ["碰"]))

    def test_kan_indices(self):
        closed = Board("1111z234678m67p99s", actions=("杠",))
        answer = {"ok": True, "action": "暗杠", "tile": "1z", "indices": [0, 1, 2, 3]}
        self.assertTrue(normalize_reply(closed, answer)["ok"])
        with self.assertRaises(ValueError):
            normalize_reply(closed, dict(answer, indices=[1, 2, 3, 4]))
        added = Board("234678m67p99s1z", melds=("111z",), concealed_kan=(False,), actions=("杠",))
        self.assertTrue(normalize_reply(added, dict(answer, action="加杠", indices=[10]))["ok"])
