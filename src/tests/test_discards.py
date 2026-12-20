"""Discard-motion regression cases from cropped, anonymized animation frames."""

from pathlib import Path
from dataclasses import replace
import unittest

import cv2
import numpy as np

from core.contracts import RoundEvent, Issue, Layout, Observation, unpack
from core.validation import validate_observation
from decision.jianyang.snapshot import board_from_state
from presentation.text import journal_text
from recognition.discards import DiscardMotion, separate_draw, from_motion
from recognition.history import RoundMemory
from test_history import EAST, frame, groups

ASSET = Path(__file__).resolve().parents[2] / "validation/details/discard-motion.png"


class TestMotion(unittest.TestCase):
    def test_real_pocket_and_river_pairs(self):
        sheet = cv2.imdecode(np.fromfile(ASSET, dtype=np.uint8), cv2.IMREAD_COLOR)
        self.assertEqual(sheet.shape, (7 * 64, 8 * 160, 3))
        for i, (seat, count, box, u, v, cut) in enumerate(
            [
                (2, 0, (1010, 226, 49, 52), 701, 44, False),
                (2, 0, (1058, 185, 49, 40), 701, 44, True),
                (3, 0, (715, 305, 68, 45), 244, 586, False),
                (3, 1, (647, 306, 68, 44), 282, 454, True),
                (1, 0, (1125, 272, 65, 42), 1555, 181, False),
                (1, 0, (1130, 306, 68, 35), 1555, 181, True),
                (2, 0, (1062, 226, 48, 51), 701, 44, None),
            ]
        ):
            frames = []
            x, y, w, h = box
            a, b = x + w // 2, y + h // 2
            for cell in np.hsplit(sheet[i * 64 : (i + 1) * 64], 8):
                im = np.zeros((1009, 1920, 3), np.uint8)
                im[v - 32 : v + 32, u - 40 : u + 40] = cell[:, :80]
                im[b - 32 : b + 32, a - 40 : a + 40] = cell[:, 80:]
                frames.append(im)
            for factor in (1, 0.75, 0.5):
                with self.subTest(row=i, scale=factor):
                    f = [
                        cv2.resize(im, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
                        for im in frames
                    ]
                    boxes = [[] for _ in range(4)]
                    boxes[seat] = [tuple(round(k * factor) for k in box)]
                    data = dict(
                        river_boxes=boxes,
                        table_scale=1010.264 * factor,
                        table_top=-1.182 * factor,
                    )
                    m = DiscardMotion(f[-1], f[-2::-1], data)
                    self.assertIs(m.opponent(seat, count, 0), cut)
                    self.assertIsNone(m.opponent(seat, count, 1))
                    self.assertIsNone(
                        DiscardMotion(f[-1], [f[0][:2], *f], data).opponent(seat, count, 0)
                    )

    def test_ambiguity_or_occlusion_is_not_a_draw_discard(self):
        for series in (
            [],
            [(True, False)] * 5,
            [(True, None), (False, None), (False, True)] * 2,
            [(True, False), (False, None), (False, True), (False, True)],
            [(True, False), (True, True), (False, False), (False, True), (False, True)],
            [(True, True), (False, True)],
            [(None, True), (False, True), (False, True)],
        ):
            self.assertIsNone(from_motion(series))
        self.assertIs(
            from_motion([(True, True), (True, None), (False, True), (False, True)]), False
        )
        self.assertIs(
            from_motion(
                [(True, False), (True, None), (False, False), (False, True), (False, True)]
            ),
            True,
        )

    def test_same_faces_must_show_lift_and_vacancy(self):
        boxes = [(5, 40, 50, 75), (57, 40, 50, 75), (125, 40, 50, 75)]
        self.assertTrue(separate_draw(boxes))
        self.assertFalse(separate_draw(boxes[:2]))
        self.assertFalse(separate_draw([]))

        def image(selected=-1, missing=-1):
            img = np.zeros((120, 185, 3), np.uint8)
            for i, (x, y, w, h) in enumerate(boxes):
                if missing == i:
                    continue
                if selected == i:
                    y -= 25
                img[y : y + h, x : x + w] = 222
            return img

        def observe(history):
            m = DiscardMotion(image(missing=2), history, dict(boxes=boxes[:2]))
            return m.own(["9p", "4s", "9p"], "9p", boxes)

        self.assertIs(observe([image(2), image()]), True)
        self.assertIs(observe([image(missing=0), image(0), image()]), False)
        self.assertIsNone(observe([image(), image(2), image()]))
        self.assertIsNone(observe([image(2), image(missing=0), image(0), image()]))
        self.assertIsNone(observe([]))


class TestCuts(unittest.TestCase):
    def test_kakan_can_hide_other_groups_for_multiple_frames(self):
        start = frame(("2s", "", "", ""))
        self.see(start)
        called = frame(("", "", "", "4z"), **groups(3, "222s"))
        first = self.see(called)
        self.assertTrue(first.ordered)
        for _ in range(3):
            self.assertIsNone(self.see(frame(("", "", "", "4z"))))
        self.assertEqual(self.see(called), first)
        self.assertEqual(first.events[1].source, 0)
        self.assertEqual(first.events[1].taken, "2s")

    def setUp(self):
        self.mem = RoundMemory()
        self.stamp = 0

    def see(self, b, **kw):
        self.stamp += 0.25
        return self.mem.observe(b, self.stamp, **kw)

    def test_wall_first_then_pocket_no_duplicates(self):
        wait = frame(remaining=69)
        self.see(EAST)
        self.see(wait)
        self.assertIsNone(self.see(replace(wait, warnings=(Issue("count"),))))
        b = replace(wait, hand=EAST.hand + "0m")
        log = self.see(b, separated=True)
        self.assertEqual(log.events, (RoundEvent(1, "draw", 0, "0m"),))
        self.assertEqual(self.see(b, separated=True), log)
        self.see(wait)
        log = self.see(frame(("0m", "", "", "")))
        self.assertIs(log.events[-1].tsumogiri, True)
        self.assertEqual(len(log.events), 2)

    def test_hand_balance_red_and_same_faces(self):
        initial = replace(EAST, hand="2345m567p56789s2z")
        for discarded, remaining, expect in [
            ("5m", "2340m567p56789s2z", False),
            ("0m", initial.hand, True),
            ("5m", initial.hand, None),
        ]:
            self.mem.clear()
            self.see(initial)
            self.see(replace(initial, hand=initial.hand + "0m", remaining=69), separated=True)
            log = self.see(frame((discarded, "", "", ""), hand=remaining))
            self.assertIs(log.events[-1].tsumogiri, expect)
        self.mem.clear()
        self.see(EAST)
        self.see(frame(hand=EAST.hand + "2z", remaining=69))
        self.assertIsNone(self.see(frame(("2z", "", "", ""))).events[-1].tsumogiri)

    def test_one_face_correction_preserves_draws_and_key_flicker_is_ignored(self):
        self.see(EAST)
        self.see(frame(hand=EAST.hand + "1s", remaining=69))
        b = frame(("1s", "2s", "", ""))
        stable = self.see(b)
        self.assertIsNone(self.see(replace(b, seat="W")))
        self.assertEqual(self.see(b), stable)
        other = replace(b, rivers=("1s", "5z", "", ""))
        self.assertIsNone(self.see(other))
        repaired = self.see(other)
        self.assertEqual(repaired.events[:-1], stable.events[:-1])
        self.assertEqual(repaired.events[-1].tiles, "5z")
        self.assertEqual(repaired.opening, stable.opening)
        self.assertTrue(repaired.ordered)

    def test_after_confirmed_riichi(self):
        b = frame(
            ("2s", "3s", "4s", "5s"),
            riichi=(False, True, False, False),
            riichi_at=(None, 0, None, None),
        )
        self.see(b)
        b = replace(b, rivers=("23s", "37s", "4s", "5s"), remaining=64)
        log = self.see(b)
        self.assertIsNone(log.events[1].tsumogiri)
        self.assertIs(log.events[-1].tsumogiri, True)

    def test_kan_replacement_and_pon_no_draw(self):
        before = frame(hand="234m567p6789s2222z", remaining=69)
        self.see(before)
        b = frame(
            hand="234m567p6789s1m",
            melds=("2222z",),
            concealed_kan=(True,),
            remaining=68,
            dora="4z7m",
            **groups(0, "2222z")
        )
        events = self.see(b, separated=True).events
        self.assertEqual([e.kind for e in events], ["kan", "draw"])
        self.assertEqual(events[-1].tiles, "1m")
        self.mem.clear()
        self.see(before)
        self.assertEqual(
            len(self.see(replace(b, hand="234m567p6788s1m"), separated=True).events), 1
        )
        for meld, hand, remaining, expected in [
            ("222z", "234m567p6789s1m", 69, ["discard", "call"]),
            ("2222z", "234m567p6789s1m", 68, ["discard", "call", "draw"]),
        ]:
            self.mem.clear()
            initial = frame(("", "", "", "2z"), hand="234m567p6789s222z", seat="S")
            self.see(initial)
            after = frame(
                hand=hand,
                seat="S",
                melds=(meld,),
                concealed_kan=(False,),
                remaining=remaining,
                **groups(0, meld)
            )
            self.assertEqual([e.kind for e in self.see(after, separated=True).events], expected)

    def test_wire_validation_and_tooltip(self):
        self.see(EAST)
        self.see(frame(hand=EAST.hand + "3s", remaining=69))
        b = frame(("3s", "3p", "", ""))
        log = self.see(b)
        b = replace(b, history=log)
        self.assertEqual(board_from_state(b.to_wire()), b)
        text = journal_text(b)
        self.assertIn("1/2", text)
        self.assertIn("三索摸", text)
        self.assertIn("三筒?", text)
        self.assertIn("MJAI 待核", text)
        layout = Layout(boxes=tuple((i * 5, 10, 5, 6) for i in range(len(unpack(b.hand)))))
        validate_observation(Observation(b, layout), 200, 100)
        for i, value in [(0, True), (1, 1), (2, "false")]:
            events = list(log.events)
            events[i] = replace(events[i], tsumogiri=value)
            invalid = replace(b, history=replace(log, events=tuple(events)))
            with self.assertRaises(ValueError):
                validate_observation(Observation(invalid, layout), 200, 100)
