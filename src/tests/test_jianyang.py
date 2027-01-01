"""Offline contract, vote history and optional JianYangAI inference tests."""

from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

from core.contracts import Board, Discard, Opening, RoundEvent, RoundLog
from core.validation import normalize_reply
from decision.check import SAMPLES
from decision.engine import JsonEngine, load_config
from decision.jianyang import FAMILIES, MANIFEST, installed
from decision.jianyang.model import SearchLimit, SuitPartitions, load_family, logits
from decision.jianyang.policy import Strategy, delegate
from decision.jianyang.snapshot import ForecastMemory, TileIds, claim_ids, restore_discards
from tools.install_jianyang import checked, family_names


def sample(hand, buttons=(), incoming=None):
    b = replace(SAMPLES["普通舍牌"], hand=hand, seat="E", actions=tuple(buttons))
    if incoming:
        return replace(b, last=Discard(3, incoming), rivers=("", "", "", incoming))
    return b


class TestAdapter(unittest.TestCase):
    def test_suit_memo_keeps_order_and_isolates_mutable_groups(self):
        calls = []

        def original(tiles):
            calls.append(tuple(tiles))
            return [[tiles[:2], tiles[2:]], [tiles[:1], tiles[1:]]]

        cache = SuitPartitions(original)
        result = cache([2, 3, 4])
        result[0][0].pop()
        result[1].clear()
        self.assertEqual(cache([2, 3, 4]), [[[2, 3], [4]], [[2], [3, 4]]])
        cache([11, 12, 13])
        self.assertEqual(calls, [(2, 3, 4), (11, 12, 13)])
        cache.deadline = 0
        with self.assertRaises(SearchLimit):
            cache([2, 3, 4])
        cache.deadline = None
        self.assertEqual(cache([2, 3, 4])[0][0], [2, 3])

    def test_search_budget_delegates_current_board_and_resets_deadline(self):
        strategy = Strategy.__new__(Strategy)
        strategy.partitions = SuitPartitions(lambda tiles: [[tiles]])
        with patch("decision.jianyang.policy.Position", side_effect=SearchLimit):
            result = strategy.propose(SAMPLES["普通舍牌"])
        self.assertIn("拆牌耗时", result["delegate"])
        self.assertNotIn("choice", result)
        self.assertIsNone(strategy.partitions.deadline)

    def test_only_fully_known_draw_only_river_can_suppress_a_prediction(self):
        from decision.jianyang.snapshot import classes
        from presentation.text import cut_summary

        class Upstream:
            level_dict = {"": 1}
            is_valid = property(lambda p: 0 in p.discard_types)

        _, opponent = classes(SimpleNamespace(OppPlayer=Upstream, MLAI=object))
        players = [opponent() for _ in range(4)]
        table = SimpleNamespace(get_player=players.__getitem__)
        p = players[1]
        p.reach_status, p.meld136, p.prios_history = False, [], [1]
        opening = Opening("123456789m1234p", (25000,) * 4, 0)
        for first, ordered, expected in (
            (True, True, False),
            (False, True, True),
            (None, True, True),
            (True, False, True),
        ):
            events = (
                RoundEvent(1, "discard", 1, "9p", tsumogiri=first),
                RoundEvent(2, "discard", 1, "1p", tsumogiri=True),
            )
            b = Board(
                opening.hand,
                rivers=("", "91p", "", ""),
                history=RoundLog(events, ordered, opening),
            )
            restore_discards(b, table, [[], [68, 36], [], []], {})
            self.assertEqual(p.is_valid, expected)
            self.assertIn("2 次" if first else "1 次", next(cut_summary(events)))
            if not expected:
                p.reach_status = True
                self.assertTrue(p.is_valid)
                p.reach_status = False
                self.assertFalse(list(cut_summary((*events, RoundEvent(3, "call", 1, "333m")))))

    def test_fixed_manifest_for_228_classifiers(self):
        keys = []
        for key, (count, layers) in FAMILIES.items():
            family = family_names(key, layers)
            self.assertEqual(len(family), count)
            keys += family
        self.assertEqual(len(set(keys)), 228)
        self.assertEqual(len(MANIFEST["sha256"]), 236)
        self.assertEqual(set(FAMILIES), set(MANIFEST["arrays"]))
        with self.assertRaises(ValueError):
            checked(keys[0], b"incorrect")
        with TemporaryDirectory() as tmp:
            path = Path(tmp)
            self.assertFalse(installed(path))
            key = next(iter(FAMILIES))
            (path / (key + ".bin")).write_bytes(b"wrong data")
            with self.assertRaises(ValueError):
                load_family(key, path)

    def test_batched_relu_equals_independent_mlp(self):
        rng = np.random.default_rng(122)
        layers = [
            (rng.normal(size=(7, m, n)), rng.normal(size=(7, n)))
            for m, n in ((3, 6), (6, 5), (5, 2))
        ]
        sample = rng.normal(size=3)
        got = logits(layers, sample)
        expected = []
        for i in range(7):
            v = sample
            for j, (w, b) in enumerate(layers):
                v = v @ w[i] + b[i]
                if j != 2:
                    v = np.maximum(0, v)
            expected.append(v)
        np.testing.assert_allclose(got, expected, atol=1e-10)

    def test_physical_red_fives_and_no_fifth_copy(self):
        pool = TileIds()
        self.assertEqual(pool.group("5055m0p0s"), [17, 16, 18, 19, 52, 88])
        self.assertEqual(pool.group("7777z"), [132, 133, 134, 135])
        for t in ("5m", "0m", "7z", "0p"):
            with self.assertRaises(ValueError):
                pool.take(t)

    def test_special_and_unknown_fields_delegate_with_reason(self):
        b = SAMPLES["普通舍牌"]
        self.assertFalse(delegate(b))
        for key in (
            "hand_number",
            "remaining",
            "seat",
            "round",
            "riichi_sticks",
            "honba",
            "points",
        ):
            self.assertTrue(delegate(replace(b, **{key: None})), key)
        self.assertIn("点数", delegate(replace(b, riichi_sticks=1)))
        self.assertIn("牌河", delegate(replace(b, remaining=41)))
        self.assertIn("一万", delegate(sample("111123m456p77s67s5z", ("杠", "过"))))
        self.assertIn("国士", delegate(sample("19m19p19s1234567z5m")))
        self.assertIn(
            "赛制", delegate(replace(SAMPLES["立直选择"], hand_number=4, east_only=None))
        )

    def test_forecast_by_distinct_discard_not_frames(self):
        models = ForecastMemory()
        player = SimpleNamespace(discard34=[], prios_history=[], waiting_prediction=[1])
        blank = SimpleNamespace(discard34=[])
        table = SimpleNamespace(get_player=lambda seat: player if seat == 1 else blank)
        bot = SimpleNamespace(
            handle_opponent_discard=lambda _: player.prios_history.append(len(player.discard34))
        )

        def run(n, **kwargs):
            events = tuple(RoundEvent(i + 1, "discard", 1, f"{i+1}p") for i in range(n))
            b = replace(
                SAMPLES["普通舍牌"], remaining=70 - n, history=RoundLog(events, False), **kwargs
            )
            player.discard34 = list(range(n))
            player.prios_history = []
            self.assertEqual(models.update(b, table, bot), {1: ["2m"]})
            return player.prios_history

        for n in range(1, 7):
            self.assertEqual(run(n), list(range(max(1, n - 3), n + 1)))
            self.assertEqual(run(n), list(range(max(1, n - 3), n + 1)))
        self.assertEqual(run(8), [8])
        self.assertEqual(run(1), [1])
        self.assertEqual(run(2, honba=2), [2])

    def test_late_cut_preserves_all_three_forecasts(self):
        memory = ForecastMemory()
        players = [
            SimpleNamespace(discard34=[], prios_history=[], waiting_prediction=[])
            for _ in range(4)
        ]
        table = SimpleNamespace(get_player=players.__getitem__)
        bot = SimpleNamespace(
            handle_opponent_discard=lambda i: players[i].prios_history.append(
                len(players[i].discard34)
            )
        )

        def run(events):
            for i in range(1, 4):
                players[i].discard34 = [int(e.tiles[0]) - 1 for e in events if e.seat == i]
                players[i].prios_history = []
            b = replace(
                SAMPLES["普通舍牌"],
                remaining=70 - len(events),
                history=RoundLog(tuple(events), True),
            )
            memory.update(b, table, bot)
            return [len(p.prios_history) for p in players[1:]]

        for cut in (True, False):
            for corrections in (dict(tiles="7p"), dict(riichi=True), dict(tsumogiri=not cut)):
                memory = ForecastMemory()
                events = []
                for n in range(4):
                    for seat in (1, 2, 3):
                        events.append(RoundEvent(len(events) + 1, "discard", seat, f"{n+1}p"))
                        run(events)
                self.assertEqual(run(events), [4, 4, 4])
                events[-1] = replace(events[-1], tsumogiri=cut)
                self.assertEqual(run(events), [4, 4, 4])
                self.assertEqual(run(events), [4, 4, 4])
                events[-1] = replace(events[-1], **corrections)
                self.assertEqual(run(events), [1, 1, 1])

    def test_claim_and_upgrade_restore_exact_duplicate_without_double_counting(self):
        log = RoundLog(
            (
                RoundEvent(1, "discard", 1, "5z"),
                RoundEvent(1, "discard", 1, "2z"),
                RoundEvent(2, "call", 2, "222z", 1, "2z"),
                RoundEvent(3, "kan", 2, "2222z"),
            ),
            False,
        )
        b = replace(SAMPLES["普通舍牌"], rivers=("", "5z", "", ""), history=log)
        called = {}
        self.assertEqual(claim_ids(b, 2, "2222z", [112, 113, 114, 115], called), (1, 112))
        players = [SimpleNamespace() for _ in range(4)]
        table = SimpleNamespace(get_player=lambda s: players[s])
        restore_discards(b, table, [[], [124], [], []], called)
        self.assertEqual(players[1].discard136, [124, 112])
        self.assertEqual(called, {1: 112})

    def test_no_cross_player_safety_inference_without_proven_order(self):
        events = (
            RoundEvent(1, "discard", 1, "5z", riichi=True),
            RoundEvent(2, "discard", 2, "9s"),
        )
        for ordered in (True, False):
            players = [SimpleNamespace(safe_tiles=[]) for _ in range(4)]
            b = replace(
                SAMPLES["普通舍牌"],
                rivers=("", "5z", "9s", ""),
                history=RoundLog(events, ordered),
                riichi=(False, True, False, False),
                riichi_at=(None, 0, None, None),
            )
            table = SimpleNamespace(get_player=lambda s: players[s])
            restore_discards(b, table, [[], [124], [104], []], {})
            self.assertEqual(players[1].safe_tiles, [26] if ordered else [])
            self.assertEqual(players[1].reach_time, 1)

    def test_illegal_actions_or_untrusted_predictions_rejected(self):
        b = SAMPLES["立直选择"]
        r = dict(ok=True, action="立直", tile="5m", indices=[3])
        for changes in [dict(points=(900, 49100, 25000, 25000)), dict(remaining=3)]:
            with self.assertRaises(ValueError):
                normalize_reply(replace(b, **changes), r)
        for bad in ({"0": ["1p"]}, {"1": ["8z"]}, {"2": ["1p"] * 8}, {"1": "1p"}):
            with self.assertRaises(ValueError):
                normalize_reply(b, dict(r, predictions=bad))


@unittest.skipUnless(installed(), "Optional offline JianYangAI assets not installed")
class TestRealJianYang(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine = JsonEngine(load_config("jianyang"))
        cls.addClassCleanup(cls.engine.close)
        cls.engine.prepare()

    def run_board(self, b):
        result = normalize_reply(b, self.engine.decide(b))
        self.assertTrue(result["ok"], result)
        return result

    def test_illegal_exchange_of_red_five_has_a_specific_reason(self):
        b = replace(
            sample("34099m678p06s", ("吃", "过"), "5m"),
            melds=("555z",),
            concealed_kan=(False,),
            calls=("555z", "", "", ""),
            call_groups=(("555z",), (), (), ()),
            dora="6s",
        )
        result = self.run_board(b)
        self.assertEqual((result["strategy"], result["action"]), ("日麻规则", "过"))
        self.assertIn("禁止食替", result["strategyNote"])
        self.assertIn("赤五", result["strategyNote"])
        self.assertNotIn("followTile", result)

    def test_deep_search_with_repeated_pinzu_never_restarts_the_worker(self):
        # These draws previously hit the real 1 s pipe timeout on each retry.
        board = Board(
            "256m122367778p4s8m",
            round="E",
            seat="W",
            hand_number=1,
            honba=0,
            riichi_sticks=0,
            points=(25000,) * 4,
            east_only=True,
            remaining=46,
            dora="8s",
            rivers=("41s231z", "42z1s1p", "8m7s3z33s3p", "92s5p3z3p741z"),
            calls=("", "", "666z222m", "345999m"),
            call_groups=((), (), ("666z", "222m"), ("345m", "999m")),
        )
        worker = self.engine.transport.proc
        for tile, expected in (("8m", "2m"), ("7s", "4s"), ("8s", "2m")):
            current = replace(board, hand=board.hand[:-2] + tile)
            reply = self.run_board(current)
            if reply["strategy"] == "JianYangAI":
                self.assertEqual((reply["action"], reply["tile"]), ("打", expected))
            else:
                self.assertEqual(reply["strategy"], "日麻规则")
                self.assertIn("拆牌耗时", reply["strategyNote"])
            self.assertEqual(self.run_board(current), reply)
            self.assertIs(self.engine.transport.proc, worker)

    def test_strategy_actions_and_followups(self):
        cases = [
            (sample("234m457p067s113z9m8s"), "打", "3z"),
            (sample("123m456p789s45m11z1p", ("立直", "过")), "立直", "1p"),
            (sample("234m456p568s555z1m5z", ("杠", "过")), "暗杠", "5z"),
            (sample("2278m234p6789s55z", ("碰", "过"), "5z"), "碰", "9s"),
            (sample("234m347p22678s55z", ("吃", "过"), "2p"), "过", None),
            (sample("234m347p2267s555z", ("碰", "杠", "过"), "5z"), "杠", None),
            (sample("2344456m234p457s", ("吃", "碰", "杠", "过"), "4m"), "过", None),
            (sample("34m135p23679s555z", ("吃", "过"), "2m"), "吃", "9s"),
            (
                replace(
                    sample("234678m67p99s1z", ("杠", "过")),
                    melds=("111z",),
                    concealed_kan=(False,),
                    calls=("111z", "", "", ""),
                ),
                "加杠",
                "1z",
            ),
        ]
        for b, action, tile in cases:
            with self.subTest(action=action, hand=b.hand):
                r = self.run_board(b)
                self.assertEqual(r.get("strategy"), "JianYangAI")
                self.assertEqual(
                    (r["action"], r.get("followTile", r.get("tile"))), (action, tile)
                )
                self.assertEqual(r, self.run_board(b))
                self.assertIn("total", r)

    def test_delegation_identifies_actual_source(self):
        for b, reason in [
            (replace(SAMPLES["普通舍牌"], points=None), "点数"),
            (sample("19m19p19s1234567z5m"), "国士"),
            (sample("1459m1349p6s24675z", ("流局", "过")), "九种九牌"),
        ]:
            r = self.run_board(b)
            self.assertEqual(r["strategy"], "日麻规则")
            self.assertIn(reason, r["strategyNote"])
            self.assertNotIn("predictions", r)
