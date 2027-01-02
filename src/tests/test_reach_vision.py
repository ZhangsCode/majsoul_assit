"""Reproducible regressions from the masked gameplay cases."""

from dataclasses import replace
import unittest
import json

import cv2
import numpy as np

from core.mjai import replay, Incomplete
from core.contracts import unpack, Issue
from core.wire import board_from_state
from decision.mortal.policy import propose, _robust_discard, Unavailable, paired_cuts
from decision.mortal import installed
from decision.engine import ROOT, JsonEngine, load_config
from recognition.history import RoundMemory
from recognition.reader import TableReader
from recognition.scoreboard import masks, number, score_cells
from recognition.table import recognize_frame
from recognition.tracking import glow_evidence
from recognition.clip import clear_river_marks
from test_mortal import incoming, draw, Fake, CHI, discard
from test_history import frame, groups


def fixture(name):
    return cv2.imdecode(
        np.frombuffer(
            (ROOT.parent / "validation/details" / (name + ".png")).read_bytes(), np.uint8
        ),
        cv2.IMREAD_COLOR,
    )


def declaration():
    b = incoming()
    return replace(
        b,
        riichi=(False, False, False, True),
        riichi_at=(None, None, None, 0),
        history=replace(b.history, events=(replace(b.history.events[0], riichi=True),)),
    )


class TestDeclaration(unittest.TestCase):

    def test_left_lightning_separates_rows_without_promoting_the_base_of_a_blown_out_tile(self):
        from recognition.table import _boxes, _rivers

        raw = np.zeros((1009, 1920, 3), np.uint8)
        widths = (
            640,
            720,
            768,
            800,
            854,
            896,
            920,
            960,
            1024,
            1080,
            1152,
            1200,
            1280,
            1366,
            1440,
            1536,
            1600,
            1680,
            1760,
            1920,
            2048,
            2560,
            3840,
        )
        expected = unpack("325z1p81m123s9p2s73m")
        for i, crop in enumerate(np.hsplit(fixture("left-reach-3m"), 4)):
            raw[240:520, 530:800] = crop
            for width in widths:
                k = width / 1920
                image = cv2.resize(raw, (width, round(1009 * k)), interpolation=cv2.INTER_AREA)
                warnings = []
                rivers, _, at, boxes = _rivers(image, _boxes(image), 1010 * k, -k, warnings)
                data = dict(
                    boxes=[[width / 2 - 1010 * k * 0.682, 0, 0, 0]],
                    rivers=["".join(row) for row in rivers],
                    river_boxes=boxes,
                    riichiAt=at,
                )
                glow, conflict = glow_evidence(image, data)
                if i < 2:
                    self.assertIsNone(glow, (i, width, rivers[3], warnings))
                    continue
                self.assertFalse(warnings or conflict, (i, width, warnings))
                self.assertEqual(rivers[3], expected, (i, width))
                self.assertEqual(at[3], 12)
                self.assertEqual(glow, dict(seat=3, tile="3m"))

    def test_ambiguous_small_declaration_is_withheld(self):
        from recognition.table import _boxes, _rivers

        raw = np.zeros((1009, 1920, 3), np.uint8)
        raw[240:520, 530:800] = np.hsplit(fixture("left-reach-3m"), 4)[2]
        k = 800 / 1920
        # Fractional resampling here erases a horizontal stroke in a tighter crop.
        image = cv2.resize(raw, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        warnings = []
        _rivers(image, _boxes(image), 1010.264 * k, -0.632 * k, warnings)
        self.assertIn(Issue("river", 3, (12,)), warnings)

    def test_one_right_rim_over_two_tiles_at_different_scales(self):
        from recognition.table import _boxes, _rivers

        raw = np.zeros((1009, 1920, 3), np.uint8)
        widths = (640, 720, 768, 800, 854, 896, 920, 960, 1024, 1080, 1152, 1200,
                  1280, 1366, 1440, 1536, 1600, 1680, 1760, 1920, 2048, 2560, 3840)
        samples = [*np.hsplit(fixture("side-light"), 2), fixture("right-reach-6p")]
        for sample, code in zip(samples, ("5z", "1p", "6p")):
            raw[260:424, 1096:1236] = sample
            for width in widths:
                k = width / 1920
                im = cv2.resize(raw, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
                rivers, _, at, boxes = _rivers(im, _boxes(im), 1010.264 * k, -1.182 * k, [])
                previous = "9s" if code == "6p" else "6z"
                self.assertEqual(rivers[1][-2:], [previous, code], width)
                if code == "6p":
                    self.assertEqual(at[1], len(rivers[1]) - 1)
                data = dict(
                    boxes=[[width / 2 - 1010.264 * k * 0.682, 0, 0, 0]],
                    rivers=["".join(row) for row in rivers],
                    river_boxes=boxes,
                    riichiAt=at,
                )
                self.assertEqual(glow_evidence(im, data), (dict(seat=1, tile=code), False), width)

    def test_rotated_rim_requires_verified_declaration_tip_and_one_continuous_frame(self):
        raw = np.zeros((1009, 1920, 3), np.uint8)
        raw[260:424, 1096:1236] = fixture("right-reach-6p")
        data = dict(
            boxes=[(271, 866, 86, 135)],
            rivers=["", "9s6p", "", "4p"],
            river_boxes=[
                [],
                [(1131, 343, 70, 36), (1136, 298, 53, 44)],
                [],
                [(600, 411, 70, 42)],
            ],
        )
        self.assertEqual(glow_evidence(raw, data), (None, True))
        data["riichiAt"] = [None, 1, None, None]
        self.assertEqual(glow_evidence(raw, data), (dict(seat=1, tile="6p"), False))
        for first, last in ((265, 295), (327, 339)):
            damaged = raw.copy()
            damaged[first:last] = 0
            self.assertEqual(glow_evidence(damaged, data), (None, True))
        for p, q in (((1128, 338), (1204, 383)), ((595, 406), (675, 458))):
            other = raw.copy()
            cv2.rectangle(other, p, q, (138, 196, 82), 5)
            self.assertEqual(glow_evidence(other, data), (None, True))

    def test_shared_rim_rejects_missing_tip_breaks_and_other_sources(self):
        raw = np.zeros((1009, 1920, 3), np.uint8)
        raw[260:424, 1096:1236] = np.hsplit(fixture("side-light"), 2)[0]
        right = [(1132, 342, 69, 42), (1127, 308, 68, 35)]
        data = dict(
            boxes=[(271, 866, 86, 135)],
            rivers=["", "65z", "", "4p"],
            river_boxes=[[], right, [], [(600, 411, 70, 42)]],
        )
        self.assertEqual(glow_evidence(raw, data), (dict(seat=1, tile="5z"), False))
        for start, end in ((260, 306), (331, 340)):
            damaged = raw.copy()
            damaged[start:end] = 30
            self.assertEqual(glow_evidence(damaged, data), (None, True))
        for a, b in (((1127, 337), (1206, 389)), ((595, 406), (675, 458))):
            other = raw.copy()
            cv2.rectangle(other, a, b, (138, 196, 82), 4)
            self.assertEqual(glow_evidence(other, data), (None, True))

    def test_pointer_on_previous_nine_keeps_the_incoming_eight(self):
        from recognition.table import _boxes, _rivers

        raw = np.zeros((1009, 1920, 3), np.uint8)
        raw[259:356, 562:655] = fixture("pointer-9m")
        widths = (
            640,
            720,
            768,
            800,
            854,
            896,
            920,
            960,
            1024,
            1152,
            1280,
            1366,
            1440,
            1600,
            1920,
            2560,
            3840,
        )
        for width in widths:
            k = width / 1920
            im = cv2.resize(raw, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
            issues = []
            rivers, _, _, _ = _rivers(im, _boxes(im), 1010.264 * k, -1.182 * k, issues)
            self.assertEqual(rivers[3], ["9m", "8p"], width)
            self.assertFalse(issues, width)
        # Without the new discard this is the last cell. It must remain
        # unresolved even when the penultimate-cell check would succeed.
        raw[311:] = 0
        issues = []
        _rivers(raw, _boxes(raw), 1010.264, -1.182, issues)
        self.assertEqual(issues, [Issue("river", 3, (0,))])

    def test_arrow_alone_does_not_identify_a_man_tile(self):
        from recognition.table import _orient, _pointer_man

        face = _orient(fixture("pointer-9m"), (20, 13, 69, 33), -3, -0.1734, pad=0.04)
        self.assertEqual(_pointer_man(face)[0], "9m")
        b, g, r = face.astype(np.int16).transpose(2, 0, 1)
        for missing in (r - g > 30, (g > 211) & (g - b > 40), np.s_[:37], np.s_[56:]):
            damaged = face.copy()
            damaged[missing] = 215
            self.assertIsNone(_pointer_man(damaged))
        self.assertIsNone(_pointer_man(np.rot90(face, 2)))

    def test_late_river_and_pulsing_pointer_at_different_scales(self):
        from recognition.table import _boxes, _rivers

        current = np.zeros((1009, 1920, 3), np.uint8)
        current[260:554, 528:798] = fixture("last-left")
        earlier = current.copy()
        # Overlay only the measured 8p cell. The tile below it is the new 6s.
        for image, cell in zip((current, earlier), np.hsplit(fixture("pointer-8p"), 2)):
            image[305:340, 575:644] = cell[8:43, 8:77]
        expected = unpack("34z1p7m61z8p275z7m98s8p6s5m8s3m6z")
        for width in (
            720,
            768,
            800,
            854,
            896,
            920,
            960,
            1024,
            1152,
            1280,
            1366,
            1440,
            1600,
            1920,
        ):
            ratio = width / 1920
            now, clear = [
                cv2.resize(f, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
                for f in (current, earlier)
            ]
            issues = []
            rivers, _, _, boxes = _rivers(
                now, _boxes(now), 1010.264 * ratio, -1.182 * ratio, issues, history=(clear,)
            )
            self.assertEqual(rivers[3], expected, width)
            self.assertEqual(len(boxes[3]), 19, width)
            self.assertFalse(issues, width)

        box = (575, 305, 69, 35)
        for region in (np.s_[310:326, 620:632], np.s_[311:322, 586:598]):
            wrong = earlier.copy()
            wrong[region] = 255
            self.assertIs(clear_river_marks(current, (wrong,), [box], 1010, -1), current)

    def test_far_red_five_with_corner_glint_and_merged_faces(self):
        from recognition.table import _boxes, _melds

        pictures = []
        for strip in np.vsplit(fixture("far-red-five"), 2):
            im = np.zeros((1009, 1920, 3), np.uint8)
            im[24:89, 415:885] = strip
            pictures.append(im)
        for width in (720, 768, 800, 960, 1100, 1280, 1366, 1440, 1600, 1920):
            ratio = width / 1920
            now, old = [
                cv2.resize(f, None, fx=ratio, fy=ratio, interpolation=cv2.INTER_AREA)
                for f in pictures
            ]
            issues = []
            calls = _melds(
                now,
                _boxes(now),
                1010.264 * ratio,
                -1.182 * ratio,
                [(1, 1, 1, 1)],
                issues,
                opponent_ankan=[],
                history=(old,),
            )
            self.assertEqual(calls[2], [unpack(g) for g in ("550m", "999m", "123m")], width)
            self.assertFalse(issues, width)

        now, old = pictures
        old[355:388, 943:986] = 255
        issues = []
        _melds(now, _boxes(now), 1010, -1, [(1, 1, 1, 1)], issues, history=(old,))
        self.assertIn(Issue("meld", 2), issues)

    def test_incomplete_deal_is_distinct_from_hand_and_meld_uncertainty(self):
        from unittest.mock import patch
        from desktop.debug import issue
        from core.contracts import Analysis

        reader = TableReader()
        self.addCleanup(reader.close)
        raw = fixture("riichi-8m")
        d = recognize_frame(raw)
        for n in (4, 8, 12):
            data = dict(
                d,
                hand="123456789m123p" if n == 12 else "12345678m" if n == 8 else "1234m",
                boxes=[(271 + i * 88, 866, 85, 135) for i in range(n)],
                scores=[0.91] * n,
                enabled=(True,) * n,
                melds=[],
                concealedKan=[],
                remaining=69,
                calls=[""] * 4,
                rivers=[""] * 4,
                warnings=[Issue("hand", 0)],
            )
            for changes, status in (
                ({}, "等待发牌"),
                (dict(remaining=58), "手牌待确认"),
                (dict(rivers=["3p", "", "", ""]), "手牌待确认"),
                (dict(warnings=[Issue("meld", 0)]), "副露待确认"),
            ):
                with patch(
                    "recognition.reader.recognize_frame", return_value=dict(data, **changes)
                ):
                    obs = reader.read(raw, 1)
                self.assertEqual(obs.status, status)
                self.assertFalse(obs.layout.marks)
                kind, _ = issue(Analysis(obs, {"ok": False}), "jianyang")
                self.assertEqual(kind, "" if status == "等待发牌" else "unread")

    def test_simultaneous_glints_on_inverted_nine_and_red_five(self):
        from recognition.clip import exposed_source
        from recognition.tiles import _match, _orient

        frames = []
        for patch in np.vsplit(fixture("synced-glints"), 2):
            pic = np.zeros((1009, 1920, 3), np.uint8)
            pic[177:240, 1045:1125] = patch[:, :80]
            pic[141:204, 1480:1580] = patch[:, 80:]
            frames.append(pic)
        old, now = frames
        snapshot = now.copy()
        for cut, seat, shear, name in (
            ((1059, 185, 48, 38), 2, 0.049, "9m"),
            ((1502, 156, 69, 29), 1, 0.308, "0m"),
        ):
            source = exposed_source(now, (old,), cut, 1010, -1, upright=seat == 2)
            self.assertIs(source, old)
            self.assertEqual(_match(_orient(source, cut, -seat, shear, 0.06))[0], name)
        self.assertTrue(np.array_equal(now, snapshot))

    def test_side_pon_with_opposite_glint_directions(self):
        raw = fixture("riichi-8m")
        raw[:835] = 0
        pair = []
        for patch in np.hsplit(fixture("right-5s-glint"), 2):
            raw[32:146, 1462:1568] = patch
            pair.append(raw.copy())
        widths = (
            1920,
            1760,
            1680,
            1664,
            1600,
            1536,
            1440,
            1366,
            1280,
            1200,
            1152,
            1080,
            1024,
            960,
            900,
            854,
            800,
            720,
        )
        for w in widths:
            with self.subTest(width=w):
                old, now = [
                    cv2.resize(pic, (w, round(w * 1009 / 1920)), interpolation=cv2.INTER_AREA)
                    for pic in pair
                ]
                d = recognize_frame(now, history=(old,))
                self.assertEqual(d["callGroups"][1], ["555s"])
                self.assertEqual(len(d["meld_boxes"][1]), 3)
                self.assertNotIn(Issue("meld", 1), d["warnings"])
                isolated = recognize_frame(now)
                if isolated["calls"][1] != "555s":
                    self.assertIn(Issue("meld", 1), isolated["warnings"])

        old, now = pair
        for rect in (np.s_[345:411, 918:995], np.s_[39:96, 22:65], np.s_[46:127, 1474:1550]):
            changed = old.copy()
            changed[rect] = 208
            d = recognize_frame(now, history=(changed, old))
            self.assertIn(Issue("meld", 1), d["warnings"])

    def test_far_third_row_with_glint_in_the_second_row(self):
        from test_recognition import tile

        raw = fixture("riichi-8m")
        raw[:835] = 0
        indicator = tile("5s")
        indicator[16:36, 60:78] = 222
        raw[44:116, 27:76] = cv2.resize(indicator[15:127, 2:78], (49, 72))
        raw[138:270, 798:1122] = fixture("far-8s")
        widths = (1920, 1680, 1600, 1536, 1440, 1366, 1280, 1200, 1152, 1080, 1024, 960, 900, 800, 720)
        for w in widths:
            with self.subTest(width=w):
                d = recognize_frame(
                    cv2.resize(raw, (w, round(w * 1009 / 1920)), interpolation=cv2.INTER_AREA)
                )
                self.assertEqual(d["rivers"][2], "1s1m5z9m9p6z6p7z6s6p1s4z31p8s")
                self.assertFalse(any(i.kind == "river" for i in d["warnings"]))

    def test_red_five_kan_followed_by_a_pon_at_fourteen_widths(self):
        raw = fixture("riichi-8m")
        raw[:835] = 0  # keep a hand anchor, remove unrelated rivers
        raw[34:274, 1454:1608] = fixture("ankan-05s-pon-2m")
        for w in (1920, 1760, 1664, 1600, 1440, 1366, 1280, 1200, 1080, 1024, 960, 854, 800, 720):
            with self.subTest(width=w):
                d = recognize_frame(
                    cv2.resize(raw, (w, round(w * 1009 / 1920)), interpolation=cv2.INTER_AREA)
                )
                self.assertEqual(d["opponentAnkan"], [(1, "0555s")])
                self.assertEqual(d["callGroups"][1], ["0555s", "222m"])
                self.assertEqual(len(d["meld_boxes"][1]), 5)
                self.assertFalse(any(w.kind == "meld" for w in d["warnings"]))
        for start, end in ((34, 65), (119, 149), (66, 91)):
            partial = raw.copy()
            partial[start:end, 1454:1570] = 0
            d = recognize_frame(partial)
            self.assertEqual(d["opponentAnkan"], [])
            self.assertIn(Issue("meld", 1), d["warnings"])

    def test_hidden_red_five_cannot_be_assumed(self):
        from recognition.melds import _opponent_caps

        raw = np.zeros((1009, 1920, 3), np.uint8)
        raw[34:274, 1454:1608] = fixture("ankan-05s-pon-2m")
        pair = [(65, "0s", 0.7, (1475, 65, 65, 35)), (91, "5s", 0.78, (1483, 91, 66, 36))]
        self.assertTrue(_opponent_caps(raw, 1, pair, 1009))
        for left, right in (("5s", "5s"), ("0s", "0s"), ("0s", "5p"), ("0s", "6s")):
            changed = [(y, t, q, box) for (y, _, q, box), t in zip(pair, (left, right))]
            self.assertFalse(_opponent_caps(raw, 1, changed, 1009))
        raw[65:100, 1475:1540, 2] = 0
        self.assertFalse(_opponent_caps(raw, 1, pair, 1009))

    def test_identical_decline_kan_can_choose_between_white_and_south(self):
        # Isolate the 4 relevant scores of the 9s ankan opportunity.
        choices = [dict(action="打", tile=t, declinedKan=True) for t in ("5z", "2z")]
        values = [[-1.0, -0.02687, -0.02451, -2.88], [-1.0, 0.01593, -0.05235, -2.98]]
        mask = sum(1 << i for i in (26, 28, 31, 42))
        scores = [dict(is_greedy=True, mask_bits=mask, q_values=q) for q in values]
        buttons = ("杠", "过")
        answer = _robust_discard(choices, scores, declined=buttons)
        self.assertEqual(answer["tile"], "2z")
        self.assertEqual(_robust_discard(choices, scores), answer)
        for change in (dict(action="暗杠"), dict(declinedKan=False), dict(declinedDraw=True)):
            with self.assertRaises(Unavailable):
                _robust_discard([dict(choices[0], **change), choices[1]], scores, declined=buttons)
        for invalid in (
            dict(mask_bits=mask ^ (1 << 42) ^ (1 << 41)),
            dict(q_values=[0, 0, 1, 1]),
        ):
            with self.assertRaises(Unavailable):
                _robust_discard(choices, [dict(s, **invalid) for s in scores], declined=buttons)

    def test_unanimous_decline_reach_never_overrides_reach_vote(self):
        choices = [dict(action="打", tile=t, declinedReach=True) for t in ("5z", "2z")]
        mask = sum(1 << i for i in (28, 31, 37))
        scores = [
            dict(is_greedy=True, mask_bits=mask, q_values=q)
            for q in ([0.12, 0.14, 0.10], [0.22, 0.13, 0.10])
        ]
        self.assertEqual(_robust_discard(choices, scores, declined={"立直", "过"})["tile"], "2z")
        with self.assertRaises(Unavailable):
            _robust_discard(
                [choices[0], dict(choices[1], action="立直")], scores, declined={"立直", "过"}
            )

    def test_lime_pointer_needs_a_verified_old_face_and_the_same_offer(self):
        from core.contracts import RoundEvent

        reader = TableReader()
        self.addCleanup(reader.close)
        b = incoming()
        old = replace(b, history=None, rivers=("", "", "", "8p4m"))
        reader.memory.previous = old
        reader.memory.live[3] = [0, 1]
        reader.memory.log = replace(
            b.history,
            events=(RoundEvent(1, "discard", 3, "8p"), replace(b.history.events[0], step=2)),
        )
        reader._confirm_river(old, 1)
        weak = replace(old, rivers=("", "", "", "2p4m"), warnings=(Issue("river", 3, (0,)),))
        frame = np.zeros((90, 71, 3), np.uint8)
        frame[7:20, 12:33] = (100, 236, 190)
        data = dict(river_boxes=[[], [], [], [(0, 0, 70, 36), (0, 36, 70, 36)]])
        self.assertEqual(reader._confirm_river(weak, 1.4, frame, data), old)
        confident = replace(weak, warnings=())
        self.assertEqual(reader._confirm_river(confident, 1.45, frame, data), old)
        self.assertEqual(reader.confirmed, (1, old))
        self.assertEqual(reader._confirm_river(weak, 1.5, frame * 0, data), weak)
        for changed in (
            replace(weak, rivers=("", "", "", "2p3m")),
            replace(weak, remaining=63),
        ):
            self.assertEqual(reader._confirm_river(changed, 1.6, frame, data), changed)
        reader.interrupt()
        self.assertEqual(reader._confirm_river(weak, 1.6, frame, data), weak)

    def test_local_binary_pon_pass_requires_exact_mask_and_unique_follow_up(self):
        class Local(Fake):
            local = True

        b = incoming("235567m444p2347s", "5m", ("碰", "过"), cut=None)

        def scores(a, b):
            return dict(is_greedy=True, mask_bits=(1 << 41) | (1 << 45), q_values=[a, b])

        pon = dict(
            type="pon",
            actor=1,
            target=0,
            pai="5m",
            consumed=["5m", "5m"],
            meta=scores(0.52, 0.49),
        )
        skip = dict(type="none", meta=scores(0.30, 0.42))
        follow = discard("7s", actor=1)
        p = propose(Local(pon, follow, skip), b)
        self.assertEqual(p["choice"]["action"], "过")
        self.assertIn("碰过", p["strategyNote"])
        p = propose(Local(dict(pon, meta=scores(0.8, 0.4)), follow, skip), b)
        self.assertEqual(p["choice"]["followTile"], "7s")
        for invalid in (
            dict(pon, meta=scores(0.4, 0.8)),
            dict(pon, meta=dict(scores(0.8, 0.4), mask_bits=(1 << 40) | (1 << 45))),
            dict(pon, meta=scores(0.42, 0.30)),
        ):
            self.assertIn("delegate", propose(Local(invalid, follow, skip), b))
        self.assertIn("delegate", propose(Local(pon, follow, pon, discard("2m", actor=1)), b))
        self.assertIn(
            "delegate",
            propose(Local(pon, follow, skip), replace(b, actions=("碰", "吃", "过"))),
        )
        self.assertIn("delegate", propose(Fake(pon, follow, skip), b))

    def test_taken_declaration_next_sideways_tile_is_not_a_second_reach(self):
        mem = RoundMemory()
        mem.observe(frame(seat="N", remaining=69), 0)
        mem.observe(
            frame(
                ("", "6m", "", ""),
                seat="N",
                remaining=69,
                riichi=(False, True, False, False),
                riichi_at=(None, 0, None, None),
            ),
            1,
        )
        taken = frame(
            seat="N",
            remaining=69,
            points=(25000, 24000, 25000, 25000),
            riichi_sticks=1,
            **groups(2, "567m")
        )
        mem.observe(taken, 2)
        mem.observe(replace(taken, rivers=("", "", "4z", "1s"), remaining=68), 3)
        mem.observe(
            replace(taken, rivers=("", "", "4z", "1s"), hand=taken.hand + "9p", remaining=67), 4
        )
        after = replace(
            taken,
            rivers=("9p", "7m", "4z", "1s"),
            remaining=66,
            riichi=(False, True, False, False),
            riichi_at=(None, 0, None, None),
        )
        log = mem.observe(after, 5)
        for item in (log, mem.observe(after, 6)):
            self.assertEqual([e.tiles for e in item.events if e.riichi], ["6m"])
            self.assertEqual(item.events[-1].tiles, "7m")
            self.assertTrue(item.events[-1].tsumogiri)

    def test_score_21400_after_reach_and_occluded_digit(self):
        aligned = np.zeros((232, 360, 3), np.uint8)
        aligned[151:180, 121:240] = fixture("score-21400")
        cells = score_cells(masks(aligned)[0], 0)
        self.assertEqual(number(cells, "score"), 21400)
        cells[1][:, :-1] = 0
        self.assertIsNone(number(cells, "score"))

    def test_weak_older_cell_under_the_arrow_needs_identical_previous_menu(self):
        reader = TableReader()
        self.addCleanup(reader.close)
        b = replace(incoming(), rivers=("", "", "", "1p4m"))
        dim = replace(b, warnings=(Issue("river", 3, (0,)),))
        self.assertEqual(reader._confirm_river(dim, 0), dim)
        reader._confirm_river(b, 1)
        self.assertEqual(reader._confirm_river(dim, 1.8), b)
        for bad in (
            replace(dim, warnings=(Issue("river", 3, (1,)),)),
            replace(dim, rivers=("", "", "", "2p4m")),
            replace(dim, remaining=68),
            replace(dim, actions=("碰", "过")),
        ):
            self.assertEqual(reader._confirm_river(bad, 2), bad)
        self.assertEqual(reader._confirm_river(dim, 2.4), dim)
        reader.interrupt()
        self.assertEqual(reader._confirm_river(dim, 2.1), dim)

    def test_daiminkan_reveal_combined_with_discard_after_observed_draw(self):
        mem = RoundMemory()
        mem.observe(frame(("", "6s", "", ""), seat="N", remaining=69), 1)
        kan = frame(seat="N", remaining=68, **groups(3, "6666s"))
        after = replace(kan, rivers=("", "", "", "2p"), dora="4z5s")
        self.assertEqual(kan.wall_gap, 1)
        self.assertEqual(after.wall_gap, 0)
        self.assertIsNone(mem.observe(kan, 2).events[-1].dora_after_draw)
        log = mem.observe(after, 3)
        self.assertTrue(log.events[-2].dora_after_draw)
        self.assertEqual(log.events[-1].tiles, "2p")
        mem.clear()
        mem.observe(frame(("", "6s", "", ""), seat="N", remaining=69), 1)
        self.assertIsNone(mem.observe(after, 3).events[-2].dora_after_draw)

    def test_reveal_after_open_kan_survives_the_next_draw_only_with_evidence(self):
        mem = RoundMemory()
        source = frame(("", "", "2p", ""), seat="W", remaining=69)
        kan = frame(seat="W", remaining=68, **groups(1, "2222p"))
        after = replace(kan, remaining=67, rivers=("", "5z", "", ""), dora="4z7p")
        self.assertEqual((kan.wall_gap, after.wall_gap), (1, 1))
        mem.observe(source, 1)
        mem.observe(kan, 2)
        self.assertIsNone(mem.observe(replace(after, warnings=(Issue("meld", 1),)), 2.1))
        log = mem.observe(after, 3)
        self.assertEqual(log.events[-2].tiles, "2222p")
        self.assertTrue(log.events[-2].dora_after_draw)
        self.assertEqual(log.events[-1].tiles, "5z")
        mem.clear()
        mem.observe(source, 1)
        left = frame(seat="W", remaining=68, **groups(3, "2222p"))
        mem.observe(left, 2)
        next_draw = replace(
            left, remaining=67, rivers=("", "", "", "5z"), dora="4z7p", hand=left.hand + "3s"
        )
        log = mem.observe(next_draw, 3, separated=True)
        self.assertEqual([e.kind for e in log.events[-3:]], ["call", "discard", "draw"])
        self.assertTrue(log.events[-3].dora_after_draw)
        for changed in (
            replace(after, rivers=("", "", "5z", "")),
            replace(after, rivers=("", "5z", "1s", ""), remaining=66),
        ):
            mem.clear()
            mem.observe(source, 1)
            mem.observe(kan, 2)
            log = mem.observe(changed, 3)
            self.assertFalse(any(e.dora_after_draw for e in log.events))
        mem.clear()
        mem.observe(source, 1)
        mem.observe(replace(kan, remaining=69), 2)
        log = mem.observe(after, 3)
        self.assertFalse(any(e.dora_after_draw for e in log.events))

    def test_inverted_three_before_it_was_called(self):
        raw = fixture("riichi-8m")
        raw[152:303, 764:1156] = fixture("inverted-3m")
        for w in (1920, 1664, 1600, 1440, 1366, 1280, 1080, 1024, 960, 854, 800):
            result = recognize_frame(
                cv2.resize(raw, (w, round(w * 1009 / 1920)), interpolation=cv2.INTER_AREA)
            )
            self.assertEqual(result["rivers"][2], "1z7s3p1m3p9s43m")

    def test_local_pairwise_sample_does_not_claim_full_consensus(self):
        for n in (7, 8, 9, 15, 16, 24, 33, 70, 90):
            rows = paired_cuts(n)
            self.assertEqual(len(set(rows)), len(rows))
            self.assertLessEqual(len(rows), 24)
            for i in range(n):
                self.assertEqual(2 * sum(row[i] for row in rows), len(rows))
                for j in range(i):
                    self.assertEqual(len({(row[i], row[j]) for row in rows}), 4)
        b = board_from_state(json.loads((ROOT / "examples/unknown-dealer.json").read_text("utf8")))
        ev = tuple(
            replace(e, tsumogiri=None) if e.kind == "discard" and e.seat and e.step < 20 else e
            for e in b.history.events
        )
        b = replace(b, history=replace(b.history, events=ev))
        # Keep known forced cuts (post-call discards) outside the unknown set.
        ev = list(b.history.events)
        for i, e in enumerate(ev):
            if e.kind == "discard" and i and ev[i - 1].kind == "call":
                ev[i] = replace(e, tsumogiri=False)
        b = replace(b, history=replace(b.history, events=tuple(ev)))
        bot = Fake(*[discard("N")] * 24)
        bot.local = True
        self.assertIn("抽样", propose(bot, b)["strategyNote"])

    def test_restart_only_before_our_first_discard(self):
        b = frame(("", "9s", "3z", "9s"), seat="N", hand="778m3378p289s3562z", remaining=66)
        log = RoundMemory().observe(b, 1, separated=True)
        self.assertEqual(unpack(log.opening.hand), unpack("778m3378p289s356z"))
        self.assertEqual([e.seat for e in log.events], [1, 2, 3, 0])
        self.assertTrue(all(e.tsumogiri is None for e in log.events))
        self.assertEqual(log.events[-1].kind, "draw")
        for broken in (
            replace(b, rivers=("3z", "9s", "3z", "9s")),
            replace(b, rivers=("", "9s", "", "9s"), remaining=67),
            replace(b, points=None),
            replace(b, riichi=(False, True, False, False)),
        ):
            log = RoundMemory().observe(broken, 1, separated=True)
            self.assertFalse(log and log.opening)
        self.assertFalse(RoundMemory().observe(b, 1, separated=False).opening)

    def test_robust_discard_checks_scores_and_legal_mask(self):
        def score(a, b):
            return dict(is_greedy=True, mask_bits=(1 << 13) | (1 << 25), q_values=[a, b])

        five = dict(action="打", tile="5p", indices=[6])
        eight = dict(action="打", tile="8s", indices=[13])
        votes = [five, eight]
        self.assertEqual(_robust_discard(votes, [score(0.413, 0.224), score(0.270, 0.309)]), five)
        for bad in (
            None,
            score(0.45, 0.15),
            score(0.224, 0.413),
            score(0.2, float("nan")),
            dict(score(0.2, 0.3), mask_bits=(1 << 27) | (1 << 25)),
            dict(score(0.2, 0.3), is_greedy=False),
        ):
            with self.assertRaises(Unavailable):
                _robust_discard(votes, [score(0.413, 0.224), bad])

    def test_active_declaration_is_the_last_dahai_not_an_acceptance(self):
        fresh = declaration()
        paid = replace(fresh, points=(25000, 25000, 25000, 24000), riichi_sticks=1)
        for b in (fresh, paid):
            p = replay(b)
            self.assertEqual([e["type"] for e in p.events[-2:]], ["reach", "dahai"])
            bot = Fake(CHI, discard("7s", actor=1))
            a = propose(bot, b)
            self.assertEqual(a["choice"]["followTile"], "7s")
            self.assertEqual(
                [e["type"] for e in bot.requests[1][1][-3:]], ["dahai", "reach_accepted", "chi"]
            )
        with self.assertRaises(Incomplete):
            replay(replace(fresh, last=None))
        with self.assertRaises(Incomplete):
            replay(replace(fresh, riichi_sticks=1))
        self.assertEqual(replay(replace(paid, last=None)).events[-1]["type"], "reach_accepted")

    def test_horizontal_eight_source_at_fourteen_widths(self):
        raw = fixture("riichi-8m")
        for width in (
            1920,
            1760,
            1664,
            1600,
            1440,
            1366,
            1280,
            1080,
            1024,
            960,
            854,
            800,
            768,
            720,
        ):
            with self.subTest(width=width):
                pic = cv2.resize(
                    raw,
                    (width, round(width * raw.shape[0] / raw.shape[1])),
                    interpolation=cv2.INTER_AREA,
                )
                d = recognize_frame(pic)
                self.assertEqual(d["riichiAt"], [None, None, None, 5])
                self.assertEqual(d["rivers"][3], "5z972s1z8m")
                self.assertEqual(glow_evidence(pic, d), ({"seat": 3, "tile": "8m"}, False))
        reader = TableReader()
        self.addCleanup(reader.close)
        obs = reader.read(raw, 1)
        self.assertFalse(obs.status)
        self.assertEqual(set(obs.board.actions), {"吃", "碰", "过"})
        self.assertEqual(obs.layout.verified, {"吃", "碰", "过"})
        self.assertEqual(obs.board.last.tile, "8m")
        self.assertEqual(obs.board.wall_gap, 0)
        self.assertFalse(obs.board.history.opening)

    def test_pointer_can_only_restore_matching_paper(self):
        now, clear = np.hsplit(fixture("pointer-5p"), 2)
        cur, old = [np.zeros((1009, 1920, 3), np.uint8) for _ in range(2)]
        cur[355:501, 595:740] = now
        old[355:501, 595:740] = clear
        box = (632, 388, 71, 38)
        result = clear_river_marks(cur, (old,), [box], 1010, -1)
        self.assertFalse(np.array_equal(result, cur))
        self.assertTrue(np.array_equal(result[390:425, 633:701], old[390:425, 633:701]))
        self.assertTrue(np.array_equal(result[426:], cur[426:]))
        wrong = old.copy()
        wrong[392:416, 646:659] = 255
        self.assertIs(clear_river_marks(cur, (wrong,), [box], 1010, -1), cur)
        wrong = old.copy()
        wrong[355:388, 943:986] = 255
        self.assertIs(clear_river_marks(cur, (wrong, old), [box], 1010, -1), cur)

    def test_hidden_ends_must_both_be_present(self):
        raw = fixture("riichi-8m")
        raw[621:912, 80:268] = fixture("ankan-1s")
        d = recognize_frame(raw)
        self.assertEqual(d["opponentAnkan"], [(3, "1111s")])
        for y in (676, 830):
            patched = raw.copy()
            patched[y : y + 52, 100:268] = 0
            rejected = recognize_frame(patched)
            self.assertFalse(rejected["opponentAnkan"])
            self.assertEqual(rejected["calls"][3], "")
            self.assertTrue(any(w.kind == "meld" and w.seat == 3 for w in rejected["warnings"]))

    def test_partial_pon_is_not_a_kan_or_four_visible_tiles(self):
        raw = fixture("riichi-8m")
        raw[:835] = 0
        raw[32:146, 1462:1568] = np.hsplit(fixture("right-5s-glint"), 2)[0]
        self.assertEqual(recognize_frame(raw)["calls"][1], "555s")
        raw[99:146, 1462:1568] = 0
        d = recognize_frame(raw)
        self.assertEqual(d["calls"][1], "")
        self.assertEqual(d["opponentAnkan"], [])
        self.assertEqual(d["warnings"].count(Issue("meld", 1)), 1)

    def test_opponent_kan_requires_observed_caps_in_both_reader_and_replay(self):
        mem = RoundMemory()
        mem.observe(frame(seat="S", remaining=69), 1)
        b = frame(
            seat="S",
            remaining=68,
            dora="4z3m",
            opponent_ankan=((3, "1111s"),),
            **groups(3, "1111s")
        )
        b = replace(b, history=mem.observe(b, 2))
        self.assertEqual(board_from_state(b.to_wire()), b)
        self.assertEqual(b.history.events[0].kind, "kan")
        self.assertEqual(
            [e["type"] for e in replay(b).events[-4:]], ["tsumo", "ankan", "dora", "tsumo"]
        )
        with self.assertRaises(Incomplete):
            replay(replace(b, opponent_ankan=()))

    def test_local_hora_must_match_the_observed_winner_and_target(self):
        class Local(Fake):
            local = True

        b = incoming("123m456p789s45m33p", "6m", ("荣和", "过"))
        valid = dict(type="hora", actor=1, target=0)
        self.assertEqual(propose(Local(valid), b)["choice"]["action"], "荣和")
        for bad in (dict(actor=0), dict(target=2), dict(target=False), dict(pai="1m")):
            self.assertIn("delegate", propose(Local({**valid, **bad}), b))

    def test_local_six_unknowns_must_all_agree(self):
        class Local(Fake):
            local = True

        b = board_from_state(json.loads((ROOT / "examples/unknown-dealer.json").read_text("utf8")))
        events = list(b.history.events)
        for i in [i for i, e in enumerate(events) if e.seat and e.kind == "discard"][:6]:
            events[i] = replace(events[i], tsumogiri=None)
        b = replace(b, history=replace(b.history, events=tuple(events)))
        bot = Local(*([discard("N")] * 64))
        self.assertIn("64种", propose(bot, b)["strategyNote"])
        self.assertEqual(len(bot.requests), 64)
        bot = Local(*([discard("N")] * 63 + [discard("7m", True)]))
        self.assertIn("不同", propose(bot, b)["delegate"])

    @unittest.skipUnless(installed(), "Optional local Mortal")
    def test_live_model_on_a_declaration_tsumo_and_ron(self):
        engine = JsonEngine(load_config("mortal"))
        self.addCleanup(engine.close)
        for b, expected in (
            (declaration(), {"过", "吃"}),
            (draw(tile="6m", actions=("自摸",)), {"自摸"}),
            (incoming("123m456p789s45m33p", "6m", ("荣和", "过")), {"荣和"}),
        ):
            r = engine.decide(b)
            self.assertEqual(r["strategy"], "Mortal 本地", r)
            self.assertIn(r["action"], expected)
