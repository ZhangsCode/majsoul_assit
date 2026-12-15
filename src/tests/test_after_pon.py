"""Reproduce a pon, first discard, and successive draws in one active planner."""

from dataclasses import replace
from unittest import TestCase

from core.contracts import Discard, RoundLog
from execution.planner import Planner
from recognition.history import RoundMemory
from test_execution import SIZE, layout, position, read


REST = "34677889s77z"


def opened(hand, river="", **kw):
    return position(
        hand, groups=("666z",), seat="N", hand_number=2, honba=0, rivers=(river, "", "", ""), **kw
    )


class TestAfterPon(TestCase):
    def setUp(self):
        self.p = Planner()
        self.time = 1.0

    def see(self, frame):
        self.time += 0.26
        return self.p.observe(frame, SIZE, self.time, pointer_clear=True)

    def send(self, frame):
        self.assertIsNone(self.see(frame))
        step = self.see(frame)
        self.assertIsNotNone(step, self.p.note)
        self.p.sent(step, self.time + 0.066)
        return step

    def test_pon_relocate_select_discard_and_three_draws(self):
        b = position(
            "7m34677889s6677z", ("碰", "过"), Discard(1, "6z"), seat="N", hand_number=2, honba=0
        )
        self.assertEqual(self.send(read(b, "碰", (9, 10), None, followTile="7m")).label, "碰")
        b = opened("7m" + REST)
        before = read(b, indices=(0,), tile="7m")
        first = self.send(before)
        self.assertEqual((first.index, first.move.tile), (0, "7m"))
        self.assertIsNone(self.see(before))  # press animation not yet lifted
        observed = read(replace(b, history=RoundLog()), indices=(0,), tile="7m")
        boxes = list(observed.observation.layout.boxes)
        x, y, w, h = boxes[0]
        boxes[0] = (x, y - 45, w, h)
        selected = layout(observed, boxes=tuple(boxes))
        second = self.send(selected)
        self.assertTrue(second.confirm)
        self.assertIsNone(self.see(selected))
        river = "7m"
        for code in ("1p", "1p", "9m"):
            wait = read(opened(REST, river), "等待", (), None)
            self.assertIsNone(self.see(wait))
            turn = read(opened(REST + code, river), indices=(10,), tile=code)
            step = self.send(turn)
            self.assertEqual((step.index, step.move.tile, step.confirm), (10, code, False))
            for _ in range(3):
                self.assertIsNone(self.see(turn))
            river += code

    def test_no_confirmation_on_single_lift_or_changed_remaining(self):
        for changed in (False, True):
            self.p.reset()
            b = opened("7m" + REST, remaining=34)
            item = read(b, indices=(0,), tile="7m")
            self.send(item)
            boxes = list(item.observation.layout.boxes)
            boxes[0] = (271, 821, 86, 135)
            up = layout(item, boxes=tuple(boxes))
            self.assertIsNone(self.see(up))
            other = replace(b, remaining=33) if changed else b
            frame = read(other, indices=(0,), tile="7m")
            self.assertIsNone(self.see(layout(frame, boxes=tuple(boxes)) if changed else frame))
            self.assertIsNone(self.see(up))
            self.assertIsNone(self.see(up))

    def test_claimed_discard_then_identical_draw_requires_provenance(self):
        mem = RoundMemory()
        old = opened(REST + "1p", remaining=69, call_groups=(("666z",), (), (), ()))
        discard = replace(old, hand=REST, rivers=("1p", "", "", ""))
        claim = replace(
            discard,
            rivers=old.rivers,
            calls=("666z", "", "", "111p"),
            call_groups=(("666z",), (), (), ("111p",)),
        )
        next_seat = replace(claim, rivers=("", "", "", "2m"))
        again = replace(next_seat, hand=old.hand, remaining=68)
        sequence = [
            replace(b, history=mem.observe(b, n))
            for n, b in enumerate([old, discard, claim, next_seat, again])
        ]
        old, discard, claim, next_seat, again = sequence
        self.assertEqual(
            [e.kind for e in again.history.events], ["call", "discard", "call", "discard", "draw"]
        )

        def draw(board):
            return read(board, indices=(10,), tile="1p")

        history = again.history.events
        for wrong in (
            replace(again, history=None),
            replace(again, remaining=69),
            replace(again, history=RoundLog(history[:-1])),
            replace(again, history=RoundLog(history[:2] + history[3:])),
            replace(again, history=RoundLog(history[:1] + history[2:])),
            replace(again, honba=1),
            replace(again, hand_number=3),
        ):
            self.p.reset()
            self.send(draw(old))
            for _ in range(2):
                self.assertIsNone(self.see(draw(wrong)))
        for observed in (True, False):
            self.p.reset()
            self.send(draw(old))
            if observed:
                for b in (discard, claim, next_seat):
                    self.assertIsNone(self.see(read(b, "等待", (), None)))
            else:
                self.time += 6
            self.assertEqual(self.send(draw(again)).move.tile, "1p")
            for _ in range(3):
                self.assertIsNone(self.see(draw(again)))
