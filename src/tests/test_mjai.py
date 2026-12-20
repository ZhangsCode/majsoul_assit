"""Four-player opening, relative seating, explicit unknowns and MJAI events."""

from dataclasses import replace
import json
from pathlib import Path
import unittest

from core.contracts import Opening, RoundEvent, RoundLog
from core.mjai import Incomplete, compare_cuts, replay, tile
from core.wire import board_from_state
from recognition.history import RoundMemory
from test_history import EAST, frame, groups


class TestReplay(unittest.TestCase):
    def test_incomplete_opposing_opening_diagnostic_only(self):
        source = Path(__file__).resolve().parents[1] / "examples/unknown-dealer.json"
        raw = json.loads(source.read_text("utf8"))
        b = board_from_state(raw)
        with self.assertRaisesRegex(Incomplete, "第 1 步对家"):
            replay(b)
        pair = compare_cuts(b)
        self.assertEqual(b.to_wire(), raw)
        self.assertEqual((pair.step, pair.seat), (1, 2))
        a, c = pair.hand_cut.events, pair.draw_cut.events
        self.assertEqual((len(a), len(c)), (109, 109))
        self.assertEqual([i for i, (x, y) in enumerate(zip(a, c)) if x != y], [3])
        self.assertEqual(a[3], dict(type="dahai", actor=2, pai="1m", tsumogiri=False))
        self.assertTrue(c[3]["tsumogiri"])
        self.assertEqual(a[-1], dict(type="tsumo", actor=0, pai="7m"))
        self.assertEqual(
            [
                e["type"]
                for e in a
                if e["type"] not in ("start_game", "start_kyoku", "dahai", "tsumo")
            ],
            ["pon", "pon", "pon", "reach", "reach_accepted", "chi"],
        )
        with self.assertRaises(Incomplete):
            compare_cuts(self.flags(b, **{"2": None}))
        with self.assertRaises(Incomplete):
            compare_cuts(self.flags(b, **{"1": False, "4": None}))
        with self.assertRaises(Incomplete):
            compare_cuts(replace(b, points=None))
        with self.assertRaises(Incomplete):
            compare_cuts(replace(b, history=replace(b.history, opening=None)))

    def test_observed_round_two_pons(self):
        raw = json.loads(
            (Path(__file__).resolve().parents[1] / "examples/observed-round.json").read_text(
                "utf8"
            )
        )
        b = board_from_state(raw)
        self.assertEqual(b.to_wire(), raw)
        p = replay(b)
        self.assertEqual(p.player_id, 0)
        self.assertEqual(len(p.events), 23)
        self.assertEqual([e["pai"] for e in p.events if e["type"] == "pon"], ["2p", "S"])
        self.assertEqual(sum(e["type"] == "tsumo" for e in p.events), 70 - b.remaining)
        self.assertEqual(p.events[-1], dict(type="tsumo", actor=2, pai="?"))
        self.assertIn("5mr", p.events[1]["tehais"][0])
        with self.assertRaisesRegex(Incomplete, "超过四张"):
            replay(replace(b, hand="22056m78p1289s4z2p"))
        with self.assertRaisesRegex(Incomplete, "赤五"):
            replay(replace(b, hand="22006m78p1289s44z"))

    def setUp(self):
        self.mem = RoundMemory()
        self.stamp = 0

    def see(self, b, separated=False):
        self.stamp += 0.25
        log = self.mem.observe(b, self.stamp, separated=separated)
        self.assertIsNotNone(log)
        return replace(b, history=log)

    def flags(self, board, **cuts):
        return replace(
            board,
            history=replace(
                board.history,
                events=tuple(
                    replace(e, tsumogiri=cuts[str(e.step)]) if str(e.step) in cuts else e
                    for e in board.history.events
                ),
            ),
        )

    def test_encoding_and_absolute_seats(self):
        self.assertEqual(
            [tile(k) for k in ("0m", "0s", "0p", "5p")], ["5mr", "5sr", "5pr", "5p"]
        )
        self.assertEqual("".join(tile(str(k) + "z") for k in range(1, 8)), "ESWNPFC")
        b = self.see(
            frame(
                hand_number=3,
                seat="S",
                remaining=69,
                points=(22000, 24000, 25000, 28000),
                riichi_sticks=1,
            )
        )
        result = replay(b)
        self.assertEqual(result.player_id, 3)
        start = result.events[1]
        self.assertEqual((start["kyoku"], start["oya"], start["kyotaku"]), (3, 2, 1))
        self.assertEqual(start["scores"], [24000, 25000, 28000, 22000])
        self.assertEqual(start["tehais"][3][-1], "S")
        self.assertTrue(all(row == ["?"] * 13 for row in start["tehais"][:3]))
        self.assertEqual(result.events[-1], dict(type="tsumo", actor=2, pai="?"))
        json.dumps(result.events)

    def test_dealer_mixed_hand_and_midhand_cannot_supply_opening(self):
        b = frame(hand=EAST.hand + "1z", remaining=69)
        for case in (
            b,
            frame(("1s", "", "", "")),
            replace(EAST, points=None),
            replace(EAST, riichi_sticks=None),
        ):
            self.mem.clear()
            seen = self.see(case)
            self.assertIsNone(seen.history.opening)
            with self.assertRaisesRegex(Incomplete, "起手"):
                replay(seen)
        self.mem.clear()
        start = self.see(b, True)
        self.assertEqual(replay(start).events[-1], dict(type="tsumo", actor=0, pai="E"))
        self.assertEqual(replay(start), replay(self.see(b, True)))
        issued = self.see(frame(("1z", "", "", "")))
        self.assertTrue(replay(issued).events[-1]["tsumogiri"])
        with self.assertRaisesRegex(Incomplete, "手牌"):
            replay(self.flags(issued, **{"2": False}))

    def test_missing_cut_unknown_order_and_riichi_payment(self):
        self.see(frame(seat="S", remaining=69))
        b = self.see(
            frame(
                ("", "", "", "1p"),
                seat="S",
                riichi=(False, False, False, True),
                riichi_at=(None, None, None, 0),
            )
        )
        with self.assertRaisesRegex(Incomplete, "手切或摸切"):
            replay(b)
        paid = self.flags(b, **{"1": False})
        with self.assertRaisesRegex(Incomplete, "扣点"):
            replay(paid)
        paid = replace(paid, points=(25000, 25000, 25000, 24000), riichi_sticks=1)
        self.assertEqual(
            [e["type"] for e in replay(paid).events[-3:]], ["reach", "dahai", "reach_accepted"]
        )
        with self.assertRaisesRegex(Incomplete, "先后"):
            replay(replace(paid, history=replace(paid.history, ordered=False)))
        with self.assertRaisesRegex(Incomplete, "余牌"):
            replay(replace(paid, remaining=68))
        with self.assertRaisesRegex(Incomplete, "当前牌河"):
            replay(replace(paid, rivers=("", "", "", "2p")))

    def test_red_chi_and_post_call_no_extra_draw(self):
        self.see(frame(seat="S", remaining=69))
        self.see(frame(("", "", "", "0m"), seat="S"))
        b = self.see(
            frame(
                ("2m", "", "", ""),
                hand="567p56789s22z",
                seat="S",
                melds=("340m",),
                concealed_kan=(False,),
                **groups(0, "340m")
            )
        )
        b = self.flags(b, **{"1": False})
        events = replay(b).events
        self.assertEqual(
            events[-2], dict(type="chi", actor=1, target=0, pai="5mr", consumed=["3m", "4m"])
        )
        self.assertEqual(events[-1], dict(type="dahai", actor=1, pai="2m", tsumogiri=False))
        self.assertEqual(sum(x["type"] == "tsumo" for x in events), 1)
        with self.assertRaisesRegex(Incomplete, "吃碰后"):
            replay(self.flags(b, **{"3": True}))
        e = list(b.history.events)
        e[1] = replace(e[1], source=None, taken=None)
        with self.assertRaisesRegex(Incomplete, "来源"):
            replay(replace(b, history=replace(b.history, events=tuple(e))))

    def test_ankan_replacement_and_real_dora(self):
        before = "234m567p6789s222z"
        self.see(frame(hand=before))
        self.see(frame(hand=before + "2z", remaining=69), True)
        b = self.see(
            frame(
                hand="234m567p6789s0m",
                melds=("2222z",),
                concealed_kan=(True,),
                remaining=68,
                dora="4z7m",
                **groups(0, "2222z")
            ),
            True,
        )
        events = replay(b).events
        self.assertEqual(
            events[-3:],
            (
                dict(type="ankan", actor=0, consumed=["S"] * 4),
                dict(type="dora", dora_marker="7m"),
                dict(type="tsumo", actor=0, pai="5mr"),
            ),
        )

    def test_daiminkan_reveal_timing(self):
        for before in [True, False, None]:
            self.mem.clear()
            self.see(frame(seat="S", remaining=69))
            self.see(frame(("", "", "", "0m"), seat="S"))
            kan = frame(seat="S", remaining=69, **groups(2, "0555m"))
            if before is True:
                self.see(replace(kan, dora="4z1p"))
            elif before is False:
                self.see(replace(kan, remaining=68))
            b = self.see(replace(kan, dora="4z1p", remaining=68))
            b = self.flags(b, **{"1": False})
            self.assertEqual(board_from_state(b.to_wire()), b)
            if before is None:
                with self.assertRaisesRegex(Incomplete, "翻宝"):
                    replay(b)
                continue
            events = replay(b).events
            self.assertEqual(
                events[-3],
                dict(type="daiminkan", actor=3, target=0, pai="5mr", consumed=["5m"] * 3),
            )
            self.assertEqual(
                [e["type"] for e in events[-2:]],
                ["dora", "tsumo"] if before else ["tsumo", "dora"],
            )

    def test_kakan_consumes_original_pon_and_added_red(self):
        events = (
            RoundEvent(1, "draw", 0, "5m"),
            RoundEvent(2, "discard", 0, "5m", tsumogiri=True),
            RoundEvent(3, "call", 3, "555m", 0, "5m"),
            RoundEvent(4, "discard", 3, "2s", tsumogiri=False),
            RoundEvent(5, "draw", 0, "3p"),
            RoundEvent(6, "discard", 0, "3p", tsumogiri=True),
            RoundEvent(7, "discard", 1, "7z", tsumogiri=False),
            RoundEvent(8, "discard", 2, "1z", tsumogiri=True),
            RoundEvent(9, "kan", 3, "5550m", dora_after_draw=False),
        )
        log = RoundLog(events, True, Opening(EAST.hand, EAST.points, 0))
        b = frame(
            ("3p", "7z", "1z", "2s"),
            history=log,
            remaining=64,
            dora="4z2p",
            **groups(3, "5550m")
        )
        out = replay(b).events
        self.assertEqual(out[-3], dict(type="kakan", actor=3, pai="5mr", consumed=["5m"] * 3))
        self.assertEqual(out[-2]["type"], "dora")
        self.assertEqual(out[-1], dict(type="tsumo", actor=3, pai="?"))
