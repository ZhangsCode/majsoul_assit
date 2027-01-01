"""Round-local journal tests. No game client, display or training assets required."""

from dataclasses import replace
import json
import unittest

from core.contracts import Board, Discard, Issue, Opening, RoundEvent, RoundLog, unpack
from decision.jianyang.snapshot import board_from_state
from recognition.history import RoundMemory
from presentation.text import journal_text, round_text, scores_text

EAST = Board(
    "234m567p56789s22z",
    round="E",
    seat="E",
    dora="4z",
    hand_number=1,
    remaining=70,
    points=(25000,) * 4,
    riichi_sticks=0,
    honba=0,
    call_groups=((), (), (), ()),
    riichi_at=(None,) * 4,
)


def frame(rows=("", "", "", ""), **opts):
    defaults = dict(remaining=70 - sum(len(unpack(r)) for r in rows))
    defaults.update(opts)
    return replace(EAST, rivers=rows, **defaults)


FRESH = RoundLog((), True, Opening(EAST.hand, EAST.points, 0))


def groups(seat, tile):
    return dict(
        calls=tuple(tile if s == seat else "" for s in range(4)),
        call_groups=tuple((tile,) if s == seat else () for s in range(4)),
    )


class TestRoundMemory(unittest.TestCase):
    def setUp(self):
        self.reader = RoundMemory()
        self.stamp = 0

    def see(self, b):
        self.stamp += 1
        return self.reader.observe(b, self.stamp)

    def test_dealer_turns_and_duplicate_frames(self):
        for i, seat in enumerate("ESWN"):
            with self.subTest(seat=seat):
                self.reader.clear()
                b = frame(("1m", "2s", "3p", "4z"), seat=seat)
                log = self.see(b)
                self.assertTrue(log.ordered)
                self.assertEqual([e.seat for e in log.events], [(n - i) % 4 for n in range(4)])
                self.assertEqual([e.step for e in log.events], [1, 2, 3, 4])
                self.assertEqual(self.see(b), log)
                self.assertTrue(all(e.to_wire()["tsumogiri"] is None for e in log.events))
                stamped = replace(b, history=log)
                self.assertEqual(board_from_state(stamped.to_wire()), stamped)

    def test_draw_and_more_than_one_turn(self):
        start = frame(("", "", "1s", "1p"), seat="W", last=Discard(3, "1p"))
        self.see(start)
        drawn = replace(start, hand=EAST.hand + "1z", remaining=67, last=None)
        log = self.see(drawn)
        self.assertEqual(log.events[-1], RoundEvent(3, "draw", 0, "1z"))
        self.assertEqual(self.see(drawn), log)
        more = frame(("1z", "1m", "12s", "12p"), seat="W")
        log = self.see(more)
        self.assertEqual([e.seat for e in log.events[3:]], [0, 1, 2, 3])
        self.assertTrue(log.ordered)
        self.assertIn("确认的自摸牌", journal_text(replace(more, history=log)))

    def test_mid_hand_paid_declaration_survives_its_tile_being_claimed(self):
        rows = ("1z", "2z", "3z", "6z")
        drawn = frame(rows, hand=EAST.hand + "4s", remaining=65)
        self.reader.annotate(drawn, 1)
        declaration = frame(
            ("1z4s", *rows[1:]),
            riichi=(True, False, False, False),
            riichi_at=(1, None, None, None),
        )
        self.reader.annotate(declaration, 2)
        claimed = frame(
            rows,
            remaining=65,
            points=(24000, 25000, 25000, 25000),
            riichi_sticks=1,
            **groups(1, "456s"),
        )
        no_payment = replace(claimed, points=EAST.points, riichi_sticks=0)
        self.assertFalse(self.reader.annotate(no_payment, 3).riichi[0])
        self.assertFalse(self.reader.annotate(replace(claimed, riichi_sticks=0), 4).riichi[0])
        paid = self.reader.annotate(claimed, 5)
        self.assertTrue(paid.riichi[0])
        self.assertIsNone(paid.riichi_at[0])
        self.assertIsNone(paid.history.opening)
        draw = replace(
            claimed, rivers=("1z", "2z5m", "3z1p", "6z4m"), remaining=62, hand=EAST.hand + "3z"
        )
        self.assertTrue(self.reader.annotate(draw, 6).riichi[0])
        occluded = replace(draw, warnings=(Issue("river", 2),))
        observed = self.reader.annotate(occluded, 6.5)
        self.assertTrue(observed.riichi[0])
        self.assertIsNone(observed.history)
        self.assertFalse(self.reader.annotate(replace(occluded, hand_number=2), 6.6).riichi[0])
        self.assertFalse(self.reader.annotate(occluded, 7.5).riichi[0])
        after = replace(
            draw,
            hand=EAST.hand,
            rivers=("1z3z", *draw.rivers[1:]),
            riichi=declaration.riichi,
            riichi_at=declaration.riichi_at,
        )
        log = self.reader.annotate(after, 8).history
        self.assertEqual([e.tiles for e in log.events if e.riichi], ["4s"])
        self.assertTrue(log.events[-1].tsumogiri)
        self.reader.clear()
        self.assertFalse(self.reader.annotate(claimed, 9).riichi[0])

    def test_full_wall_with_repeat_frames_and_next_hand(self):
        # Use a real four-copy pool, with one indicator and our 13 tiles reserved.
        deck = unpack(("123456789m123456789p123456789s1234567z") * 4)
        for tile in unpack(EAST.hand + EAST.dora):
            deck.remove(tile)
        rows = [""] * 4
        self.see(frame())
        for i, tile in enumerate(deck[:70]):
            seat = i % 4
            if seat == 0:
                draw = frame(tuple(rows), hand=EAST.hand + tile, remaining=69 - i)
                log = self.see(draw)
                self.assertEqual(self.see(draw), log)
                self.assertEqual(log.events[-1].kind, "draw")
            rows[seat] += tile
            board = frame(tuple(rows))
            log = self.see(board)
            self.assertTrue(log.ordered)
            self.assertEqual(self.see(board), log)
        self.assertEqual(board.remaining, 0)
        self.assertEqual([e.step for e in log.events], list(range(1, 89)))
        discards = [e for e in log.events if e.kind == "discard"]
        self.assertEqual([e.tiles for e in discards], deck[:70])
        for e in discards:
            expected = True if e.seat == 0 and e.tiles not in unpack(EAST.hand) else None
            self.assertIs(e.to_wire()["tsumogiri"], expected)
        final = replace(board, history=log)
        request = {"version": 1, "id": 999, "state": final.to_wire()}
        self.assertLess(len(json.dumps(request, separators=(",", ":")).encode()), 32768)
        self.assertEqual(board_from_state(request["state"]), final)
        self.assertEqual(self.see(frame(hand_number=2, seat="N")), FRESH)

    def test_incomplete_frame_is_never_a_draw(self):
        self.see(frame())
        log = self.see(frame(hand="1z" + EAST.hand, remaining=69))
        self.assertFalse(log.events)
        self.assertIsNone(self.see(frame(remaining=60)))
        self.assertIsNone(self.see(frame(("1p", "", "", ""), remaining=70)))
        self.assertIsNone(self.see(frame(warnings=(Issue("count"),))))
        for name in ("hand_number", "honba", "seat", "remaining", "round"):
            self.assertIsNone(self.see(replace(EAST, **{name: None})))
        self.assertIsNone(self.see(replace(EAST, dora="")))

    def test_claimed_tail_kept_even_if_face_repeats(self):
        before = frame(("11m", "2m", "3p", "4p"))
        self.see(before)
        after = frame(("1m", "2m1z", "3p", "4p"), **groups(1, "123m"))
        log = self.see(after)
        self.assertTrue(log.ordered)
        self.assertEqual(log.events[-2], RoundEvent(6, "call", 1, "123m", 0, "1m"))
        self.assertEqual(log.events[-1], RoundEvent(7, "discard", 1, "1z", tsumogiri=False))
        self.assertEqual(self.see(after), log)
        self.assertEqual([e.tiles for e in log.events if e.seat == 0], ["1m", "1m"])
        self.assertIn("下家鸣了自家的一万", journal_text(replace(after, history=log)))

    def test_no_fabricated_source_for_initial_call_or_same_face_replacement(self):
        after = frame(("1m", "1s", "3p", "4p"), **groups(1, "123m"))
        log = self.see(after)
        self.assertFalse(log.ordered)
        self.assertEqual({e.step for e in log.events}, {1})
        self.assertIsNone(log.events[0].source)
        self.reader.clear()
        self.see(frame(("1m", "", "", "")))
        log = self.see(after)
        self.assertFalse(log.ordered)
        self.assertIsNone(log.events[1].source)
        self.assertIsNone(log.events[1].taken)

    def test_wrong_chi_owner_and_impossible_same_round_changes_rejected(self):
        before = frame(("1m", "", "", ""))
        first = self.see(before)
        self.assertIsNone(self.see(frame(("", "", "2p", ""), **groups(2, "123m"))))
        self.assertEqual(self.see(before), first)
        conflict = frame(("2m", "", "", ""))
        self.assertIsNone(self.see(conflict))
        self.assertEqual(self.see(before), first)
        self.assertIsNone(self.see(conflict))
        repaired = self.see(frame(("2m", "1p", "", "")))
        self.assertEqual([e.tiles for e in repaired.events], ["2m", "1p"])

    def test_kakan_preserves_pon_history(self):
        self.see(frame(("5z", "", "", "")))
        self.see(frame(("", "", "9p", ""), **groups(2, "555z")))
        now = frame(("", "", "9p", ""), remaining=67, dora="4z2z", **groups(2, "5555z"))
        log = self.see(now)
        self.assertEqual(log.events[-1], RoundEvent(4, "kan", 2, "5555z"))
        self.assertEqual(log.events[1], RoundEvent(2, "call", 2, "555z", 0, "5z"))
        self.assertEqual(self.see(now), log)

    def test_concealed_kan_and_post_kan_discard(self):
        self.see(frame(hand=EAST.hand + "2z", remaining=69))
        hand = "234m567p6789s"
        b = frame(
            ("1s", "", "", ""),
            hand=hand,
            melds=("2222z",),
            concealed_kan=(True,),
            dora="4z5m",
            remaining=68,
            **groups(0, "2222z"),
        )
        log = self.see(b)
        self.assertEqual(log.events[0], RoundEvent(1, "kan", 0, "2222z"))
        self.assertEqual(log.events[-1], RoundEvent(2, "discard", 0, "1s"))

    def test_riichi_marker_arrives_later_and_does_not_add_a_tile(self):
        b = frame(("9p", "1z", "", ""))
        self.see(b)
        declared = replace(
            b,
            riichi=(False, True, False, False),
            riichi_at=(None, 0, None, None),
            riichi_sticks=1,
            points=(25000, 24000, 25000, 25000),
        )
        log = self.see(declared)
        self.assertEqual(len(log.events), 2)
        self.assertTrue(log.events[1].riichi)
        self.assertEqual(self.see(declared), log)
        self.assertIn("立直横牌", journal_text(replace(b, history=log)))
        self.assertIn("供托 1", round_text(declared))
        self.assertIn("下家 24,000", scores_text(declared))

    def test_skip_over_animation_and_continue_from_prefix(self):
        before = frame(("1z", "2z", "3z", "4z"))
        self.see(before)
        self.assertIsNone(self.see(replace(before, remaining=61)))
        log = self.see(frame(("15z", "26z", "37z", "4z")))
        self.assertTrue(log.ordered)
        self.assertEqual([e.tiles for e in log.events], [f"{i}z" for i in range(1, 8)])

    def test_no_cross_seat_claim_when_order_is_ambiguous(self):
        log = self.see(frame(("1m", "", "", "1p")))
        self.assertFalse(log.ordered)
        self.assertEqual(log.events[0].step, log.events[-1].step)
        self.reader.clear()
        log = self.see(frame(("1m", "1p", "", ""), last=Discard(3, "1p")))
        self.assertFalse(log.ordered)

    def test_round_changes_dealer_and_timeouts_clear_the_journal(self):
        start = frame(("1p", "2p", "", ""))
        for changes in (
            dict(round="S"),
            dict(seat="W"),
            dict(hand_number=2),
            dict(honba=1),
            dict(dora="1s"),
        ):
            self.reader.clear()
            self.see(start)
            self.assertEqual(self.see(frame(**changes)), FRESH)
        self.see(start)
        self.stamp += 100
        self.assertEqual(self.see(frame()), FRESH)
        self.see(start)
        self.assertEqual(self.reader.observe(frame(), 0.1), FRESH)
