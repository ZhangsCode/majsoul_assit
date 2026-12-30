"""Offline inference, two-stage choices, and untrusted MJAI responses."""

import json
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest

from core.contracts import Board, Discard, Opening, RoundEvent, RoundLog
from core.validation import normalize_reply
from core.wire import board_from_state
from decision.engine import ROOT, JsonEngine, load_config
from decision.mortal import checked, installed, verify
from decision.mortal.policy import plan, propose, translate
from decision.mortal.worker import Worker

POINTS = (25000,) * 4


def draw(hand="123m456p789s45m11z", tile="1p", actions=()):
    return Board(
        hand + tile,
        seat="E",
        round="E",
        hand_number=1,
        remaining=69,
        dora="4z",
        points=POINTS,
        riichi_sticks=0,
        honba=0,
        actions=actions,
        history=RoundLog((RoundEvent(1, "draw", 0, tile),), True, Opening(hand, POINTS, 0)),
    )


def incoming(hand="235567m444p2347s", tile="4m", buttons=("吃", "过"), cut=False):
    return Board(
        hand,
        seat="S",
        round="E",
        hand_number=1,
        remaining=69,
        dora="4z",
        points=POINTS,
        riichi_sticks=0,
        honba=0,
        actions=buttons,
        last=Discard(3, tile),
        rivers=("", "", "", tile),
        history=RoundLog(
            (RoundEvent(1, "discard", 3, tile, tsumogiri=cut),), True, Opening(hand, POINTS, 0)
        ),
    )


def discard(pai, drawn=False, actor=0):
    return dict(type="dahai", pai=pai, actor=actor, tsumogiri=drawn)


class Fake:
    label = "测试模型"
    compare = True

    def __init__(self, *actions):
        self.requests = []
        self.actions = iter(actions)

    def react(self, player, events):
        self.requests.append((player, events))
        return next(self.actions)


CHI = dict(type="chi", pai="4m", actor=1, target=0, consumed=["2m", "3m"])
SKIP = dict(type="none")


class TestMortal(unittest.TestCase):
    def test_unverified_dependencies_fail_closed(self):
        with self.assertRaises(ValueError):
            checked("model.py", b"changed")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "ot_settings.json").write_text("{}", "utf8")
            with self.assertRaisesRegex(ValueError, "在线配置"):
                verify(folder)

    def test_tsumogiri_selects_physical_copy_and_keeps_red(self):
        b = draw(tile="5m")
        a = propose(Fake(discard("5m", True)), b)
        c = propose(Fake(discard("5m")), b)
        self.assertEqual(a["choice"]["indices"], [13])
        self.assertEqual(c["choice"]["indices"], [10])
        r = propose(Fake(discard("5mr", True)), draw(tile="0m"))
        self.assertEqual(r["choice"]["tile"], "0m")
        self.assertEqual(r["choice"]["indices"], [13])

    def test_forged_actions_are_not_proposals(self):
        for bad in [
            None,
            {},
            dict(type="none"),
            dict(type="reach", actor=0),
            discard("1p", False),
            discard("1p", True, False),
            discard("N", True),
            discard("5mr"),
            discard("1p", 1),
            discard("1p", True, 1),
            {"type": "dahai", "pai": "1p", "actor": 0, "indices": [13]},
        ]:
            self.assertIn("delegate", propose(Fake(bad), draw()), bad)

    def test_reach_is_replayed_once_without_foreign_metadata(self):
        b = draw(actions=("立直", "过"))
        bot = Fake(dict(type="reach", actor=0, meta={"ignore": 1}), discard("1p", True))
        r = propose(bot, b)["choice"]
        self.assertEqual((r["action"], r["tile"], r["indices"]), ("立直", "1p", [13]))
        self.assertEqual(
            bot.requests[1][1], bot.requests[0][1] + (dict(type="reach", actor=0),)
        )
        self.assertIn("delegate", propose(Fake(dict(type="reach", actor=0), SKIP), b))
        self.assertTrue(propose(Fake(discard("1p", True)), b)["choice"]["declinedReach"])

    def test_chi_requires_exact_last_and_legal_follow(self):
        bot = Fake({**CHI, "extra": 123}, discard("7s", actor=1))
        a = propose(bot, incoming())["choice"]
        self.assertEqual((a["action"], a["followTile"], a["indices"]), ("吃", "7s", [0, 1]))
        self.assertEqual(bot.requests[-1][1][-1], CHI)
        for bad in [
            dict(actor=3),
            dict(target=2),
            dict(target=False),
            dict(pai="3m"),
            dict(consumed=["1m", "2m"]),
            dict(consumed=["2m", "5m"]),
        ]:
            bot = Fake({**CHI, **bad}, discard("7s", actor=1))
            self.assertIn("delegate", propose(bot, incoming()))
            self.assertEqual(len(bot.requests), 1)
        for bad in (discard("7s", True, 1), discard("1m", actor=1), SKIP):
            self.assertIn("delegate", propose(Fake(CHI, bad), incoming("123567m444p2347s")))

    def test_pon_and_kan_variants(self):
        b = incoming("055m456p77889s11z", "5m", ("碰", "杠", "过"))
        pon = dict(type="pon", actor=1, target=0, pai="5m", consumed=["5mr", "5m"])
        r = propose(Fake(pon, discard("8s", actor=1)), b)["choice"]
        self.assertEqual((r["indices"], r["followTile"]), ([0, 1], "8s"))
        kan = dict(pon, type="daiminkan", consumed=["5mr", "5m", "5m"])
        self.assertEqual(propose(Fake(kan), b)["choice"]["action"], "杠")
        c = draw("055m456p77889s11z", "5m", ("杠", "过"))
        ankan = dict(type="ankan", actor=0, consumed=["5mr", "5m", "5m", "5m"])
        self.assertEqual(propose(Fake(ankan), c)["choice"]["indices"], [0, 1, 2, 13])
        add = dict(type="kakan", actor=0, pai="5m", consumed=["5mr", "5m", "5m"])
        d = replace(c, hand="456p77889s11z5m", melds=("055m",), concealed_kan=(False,))
        self.assertEqual(translate(Fake(add), d, plan(c).traces[0])["action"], "加杠")

    def test_continue_or_abort_nine_terminals(self):
        b = draw("1459m1349p6s2467z", "5z", ("流局", "过"))
        self.assertEqual(
            propose(Fake(dict(type="ryukyoku", actor=0)), b)["choice"]["action"], "流局"
        )
        self.assertTrue(propose(Fake(discard("4m")), b)["choice"]["declinedDraw"])

    def test_bounded_combinations_compare_the_last_branch_too(self):
        b = board_from_state(
            json.loads((ROOT / "examples/unknown-dealer.json").read_text("utf8"))
        )

        def uncertain(count):
            events = list(b.history.events)
            for i in [i for i, e in enumerate(events) if e.seat and e.kind == "discard"][
                :count
            ]:
                events[i] = replace(events[i], tsumogiri=None)
            return replace(b, history=replace(b.history, events=tuple(events)))

        common = [discard("N")] * 8
        self.assertIn("8种", propose(Fake(*common), uncertain(3))["strategyNote"])
        self.assertIn(
            "不同", propose(Fake(*common[:-1], discard("7m", True)), uncertain(3))["delegate"]
        )
        bot = Fake(*common)
        self.assertIn("范围", propose(bot, uncertain(4))["delegate"])
        self.assertFalse(bot.requests)
        self.assertIsNone(b.history.events[0].tsumogiri)

    def test_independent_consensus_includes_follow_tile(self):
        b = incoming(cut=None)
        before = b.to_wire()
        bot = Fake(CHI, discard("7s", actor=1), CHI, discard("7s", actor=1))
        p = propose(bot, b)
        self.assertIn("同选", p["strategyNote"])
        self.assertEqual(b.to_wire(), before)
        self.assertEqual([e[-1]["tsumogiri"] for _, e in bot.requests[::2]], [False, True])
        for more in ((SKIP,), (CHI, discard("6m", actor=1))):
            conflict = Fake(CHI, discard("7s", actor=1), *more)
            self.assertIn("不同", propose(conflict, b)["delegate"])

    def test_never_infer_on_missing_input_win_or_wait(self):
        for b in (
            replace(draw(), history=None),
            replace(incoming(), actions=(), last=None),
            draw(actions=("自摸",)),
            incoming(buttons=("荣和", "过")),
            incoming(buttons=("吃",)),
            replace(draw(), remaining=45),
        ):
            bot = Fake(SKIP)
            self.assertIn("delegate", propose(bot, b))
            self.assertFalse(bot.requests)

    def test_duplicate_frames_reuse_local_result_and_refresh_sequence(self):
        b = incoming()
        bot = Fake(CHI, discard("7s", actor=1))
        worker = Worker(bot)
        self.addCleanup(worker.close)
        self.assertTrue(worker.ready())
        for i in range(1, 4):
            a = worker.decide(dict(id=i, state=b.to_wire()))
            self.assertEqual(a["strategy"], bot.label)
            self.assertEqual(a["followTile"], "7s")
            self.assertIn("total", a)
        self.assertEqual(len(bot.requests), 2)

    def test_call_discard_checks_kuikae_after_new_capture(self):
        b = incoming("123567m444p2347s")
        denied = propose(Fake(CHI, discard("1m", actor=1)), b)
        self.assertIn("禁止食替", denied["delegate"])
        b = replace(
            b,
            hand="1567m444p2347s",
            actions=(),
            last=None,
            melds=("234m",),
            concealed_kan=(False,),
            calls=("234m", "", "", ""),
            rivers=("", "", "", ""),
            history=replace(
                b.history,
                events=b.history.events + (RoundEvent(2, "call", 0, "234m", 3, "4m"),),
            ),
        )
        self.assertEqual(propose(Fake(discard("1m", actor=1)), b), denied)
        self.assertEqual(propose(Fake(discard("7s", actor=1)), b)["choice"]["tile"], "7s")

    @unittest.skipUnless(installed(), "Optional third-party Mortal files not installed")
    def test_real_model_and_replay(self):
        engine = JsonEngine(load_config("mortal"))
        self.addCleanup(engine.close)
        b = draw(actions=("立直", "过"))
        r = normalize_reply(b, engine.decide(b))
        self.assertEqual(r["strategy"], "Mortal 本地")
        self.assertIn(r["action"], ("打", "立直"))
        unknown = board_from_state(
            json.loads((ROOT / "examples/unknown-dealer.json").read_text("utf8"))
        )
        result = normalize_reply(unknown, engine.decide(unknown))
        self.assertEqual(result["strategy"], "Mortal 本地")
        self.assertIn("两种切法同选", result["strategyNote"])
        self.assertEqual((result["action"], result["tile"]), ("打", "4z"))
        for filename, action, follow in (
            ("mortal-pon.json", "碰", "8p"),
            ("mortal-cuts.json", "过", None),
        ):
            board = board_from_state(
                json.loads((ROOT / "examples" / filename).read_text("utf8"))
            )
            reply = normalize_reply(board, engine.decide(board))
            self.assertEqual(reply["strategy"], "Mortal 本地")
            self.assertEqual((reply["action"], reply.get("followTile")), (action, follow))
        fallback = engine.decide(replace(unknown, history=None))
        self.assertEqual(fallback["strategy"], "日麻规则")
        self.assertIn("待", fallback["strategyNote"])
