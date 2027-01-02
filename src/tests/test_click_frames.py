"""Synthetic menu and hover frames. No screen sampling or system input."""

from dataclasses import replace
from pathlib import Path
import unittest
import cv2
import numpy as np

from core.contracts import Analysis, Discard, Issue, unpack
from execution.guards import FACES
from execution.planner import Planner
from execution.visual import _moving_light, matches
from presentation.text import caption, view_data
from recognition.actions import button_matches, patterns
from recognition.menu import read_menu
from recognition.reader import TableReader
from recognition.table import recognize_frame
from test_recognition import board, tile
from test_execution import position, read, SIZE


def choices(pairs):
    frame = board(unpack("235567m444p2347s"))[23:].copy()
    x = 960 - (sum(len(g) for g in pairs) * 85 + 32 * (len(pairs) - 1)) // 2
    for group in pairs:
        for t in group:
            pic = tile(t)
            pic[16:36, 60:78] = 222
            frame[681:800, x : x + 82] = cv2.resize(pic[15:127, 2:78], (82, 119))
            x += 85
        x += 32
    return frame


def input_board():
    return board(unpack(position().hand))[23:].copy()


def pass_pairs():
    path = Path(__file__).resolve().parents[2] / "validation/details/pass-glint-2s.png"
    strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
    return [np.hsplit(p, 2) for row in np.vsplit(strip, 13) for p in np.hsplit(row, 2)]


class TestClickFrames(unittest.TestCase):
    def setUp(self):
        self.r = read(position())
        p = Planner()
        p.observe(self.r, SIZE, 1)
        self.a = p.observe(self.r, SIZE, 1.35)
        self.img = input_board()

    def test_pass_rechecks_non_target_dora_during_glints(self):
        pairs = pass_pairs()
        call = position("8m2345679p23345s", ("吃", "过"), Discard(3, "7p"), dora="1s")
        reach = position("2345679p2334581s", ("立直", "过"), dora="1s")
        for result in (
            read(call, "过", [], None),
            read(reach, "打", [12], "8s", declinedReach=True),
        ):
            b, layout = result.observation.board, result.observation.layout
            planner = Planner()
            planner.observe(result, SIZE, 1)
            step = planner.observe(result, SIZE, 1.35)
            self.assertEqual((step.kind, step.label), ("button", "过"))
            before = board(unpack(b.hand))[23:].copy()
            for label, (u, v, _) in layout.marks.items():
                text = cv2.resize(patterns()[label], (150, 90))
                before[v - 45 : v + 45, u - 75 : u + 75] = text[:, :, None]
            after = before.copy()
            idx = unpack(b.hand).index("2s")
            x, y, w, h = layout.boxes[idx]
            area = np.s_[y : y + h, x : x + w]
            for n, (a, z) in enumerate(pairs):
                before[area], after[area] = a, z
                # The last pair is a real change from seven-pin to two-sou.
                for hover in (False, True):
                    self.assertEqual(
                        matches(before, after, layout, step, hover=hover),
                        n != 25,
                        (b.actions, n, hover),
                    )
            self.assertFalse(matches(after, before, layout, step))
            before[area], after[area] = pairs[11]
            for change in (
                dict(dora="2s"),
                dict(warnings=(Issue("dora"),)),
                dict(warnings=(Issue("count"),)),
            ):
                altered = replace(step, move=replace(step.move, before=replace(b, **change)))
                self.assertFalse(matches(before, after, layout, altered))
            target = replace(step, move=replace(step.move, indices=(idx,)))
            self.assertFalse(matches(before, after, layout, target))
            self.assertFalse(matches(before, after, layout, replace(step, label=b.actions[0])))
            for u, v, _ in layout.marks.values():
                changed = after.copy()
                changed[v - 45 : v + 45, u - 75 : u + 75] = 255
                self.assertFalse(matches(before, changed, layout, step))
            after[area] = 255
            self.assertFalse(matches(before, after, layout, step, hover=True))

    def test_pass_glints_reject_all_other_faces_in_both_directions(self):
        pairs = pass_pairs()
        box = (0, 0, 86, 135)
        y, x = np.indices((135, 86))
        for code in FACES + ("0m", "0p", "0s"):
            if code == "2s":
                continue
            face = tile(code)[16:125, 3:77].copy()
            face[:19, 57:] = 222
            if code == "5z":
                face[:20, 37:] = 222
            plain = cv2.resize(face, (86, 135))
            for phase in (-20, 25, 54, 78, 110, 130):
                band = np.clip(1 - abs(x + 0.46 * y - phase) / 20, 0, 1)
                other = np.clip(plain + band[:, :, None] * 146, 0, 255).astype(np.uint8)
                for ref in (*pairs[1], pairs[11][1]):
                    self.assertFalse(
                        _moving_light(ref, other, box, 0, passing=True), (code, phase)
                    )
                    self.assertFalse(
                        _moving_light(other, ref, box, 0, passing=True), (code, phase)
                    )

    def test_stationary_red_five_with_a_wide_glint_is_never_a_substitute(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/red-glint-0p.png"
        strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        b = position("33445m3066p5588s6z", dora="1z")
        result = read(b, "打", [13], "6z")
        layout = result.observation.layout
        planner = Planner()
        planner.observe(result, SIZE, 1)
        step = planner.observe(result, SIZE, 1.35)
        before = board(unpack(b.hand))[23:].copy()
        after = before.copy()
        x, y, w, h = layout.boxes[6]
        area = np.s_[y : y + h, x : x + w]
        for pair in np.vsplit(strip, 6):
            before[area], after[area] = np.hsplit(pair, 2)
            for hover in (False, True):
                self.assertTrue(matches(before, after, layout, step, hover=hover))
            # Same artwork with the red ink removed, a disabled face or a white obstruction.
            after[area] = cv2.cvtColor(before[area], cv2.COLOR_BGR2GRAY)[:, :, None]
            self.assertFalse(matches(before, after, layout, step, hover=True))
            after[area] = (before[area] * 0.66).astype(np.uint8)
            self.assertFalse(matches(before, after, layout, step))
            after[area] = 255
            self.assertFalse(matches(before, after, layout, step))
        before[area], after[area] = np.hsplit(strip[-135:], 2)
        move = replace(step.move, indices=(6,), tile="0p")
        self.assertFalse(
            matches(
                before, after, layout, replace(step, move=move, index=6, box=layout.boxes[6])
            )
        )
        normal = replace(b, hand=b.hand.replace("3066p", "3566p"))
        self.assertFalse(
            matches(before, after, layout, replace(step, move=replace(step.move, before=normal)))
        )

    def test_live_rejected_red_man_before_pass_and_unrelated_discard(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/red-glint-0m.png"
        strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        call = position("067m445677p23s66z", ("吃", "过"), Discard(3, "8p"), dora="5z")
        draw = position("067m445677p23s66z8p", dora="5z")
        for pair, result in zip(
            np.vsplit(strip, 2), (read(call, "过", [], None), read(draw, "打", [8], "7p"))
        ):
            b, layout = result.observation.board, result.observation.layout
            planner = Planner()
            planner.observe(result, SIZE, 1)
            step = planner.observe(result, SIZE, 1.35)
            self.assertNotIn(0, step.move.indices)
            before = board(unpack(b.hand))[23:].copy()
            after = before.copy()
            x, y, w, h = layout.boxes[0]
            area = np.s_[y : y + h, x : x + w]
            before[area], after[area] = np.hsplit(pair, 2)
            self.assertTrue(matches(before, after, layout, step))
            changed = after.copy()
            u, v, dx, dy = step.box
            changed[v : v + dy, u : u + dx] = 255
            self.assertFalse(matches(before, changed, layout, step))

    def test_normal_five_bamboo_requires_all_four_green_corners(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/ordinary-glint-5s.png"
        strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        call = position("11223m2457p4456s", ("吃", "过"), Discard(3, "7s"), dora="4s")
        cases = [
            read(position("11223m245p4456s1z1s", dora="4s"), "打", [13], "1s"),
            read(call, "过", [], None),
            read(position("112233m4579p456s8m", dora="4s"), "打", [6], "4p"),
        ]
        for pair, result, width in zip(np.vsplit(strip, 3), cases, (85, 86, 86)):
            b, layout = result.observation.board, result.observation.layout
            planner = Planner()
            planner.observe(result, SIZE, 1)
            step = planner.observe(result, SIZE, 1.35)
            before = board(unpack(b.hand))[23:].copy()
            after = before.copy()
            i = unpack(b.hand).index("5s")
            boxes = list(layout.boxes)
            x, y, _, h = boxes[i]
            boxes[i] = x, y, width, h
            layout = replace(layout, boxes=tuple(boxes))
            area = np.s_[y : y + h, x : x + width]
            a, z = (im[:, :width] for im in np.hsplit(pair, 2))
            before[area], after[area] = a, z
            for hover in (False, True):
                self.assertTrue(matches(before, after, layout, step, hover=hover))
            for altered in (
                replace(b, dora="3s"),
                replace(b, warnings=(Issue("count"),)),
                replace(b, hand=b.hand.replace("56s", "06s")),
            ):
                self.assertFalse(
                    matches(
                        before,
                        after,
                        layout,
                        replace(step, move=replace(step.move, before=altered)),
                    )
                )
            for change in (tile("0s"), tile("6s"), tile("5p")):
                after[area] = cv2.resize(change[16:125, 3:77], (width, h))
                self.assertFalse(matches(before, after, layout, step, hover=True))
            red = z.copy()
            blue, green, r = cv2.split(z.astype(np.int16))
            ink = green - np.maximum(blue, r) > 26
            red[ink] = red[ink][:, [0, 2, 1]]
            after[area] = red
            self.assertFalse(matches(before, after, layout, step))
            after[area] = 255
            self.assertFalse(matches(before, after, layout, step))

    def test_glint_on_an_unselected_five_pin_before_discard_and_declining_kan(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/ordinary-glint-5p.png"
        strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        for pair, hand, idx, width, target, code, actions in zip(
            np.vsplit(strip, 3),
            ("245677p5s0m", "0m45677p5s3z", "45677p57s4z"),
            (2, 2, 1),
            (85, 85, 86),
            (0, 7, 7),
            ("2p", "3z", "4z"),
            ((), ("杠", "过"), ()),
        ):
            b = position(hand, actions, groups=("888m", "505p"), dora="4p")
            result = read(b, "打", [target], code, declinedKan=bool(actions))
            planner = Planner()
            planner.observe(result, SIZE, 1)
            step = planner.observe(result, SIZE, 1.35)
            self.assertEqual(step.label, "过" if actions else "舍牌")
            layout = result.observation.layout
            boxes = list(layout.boxes)
            x, y, _, h = boxes[idx]
            boxes[idx] = x, y, width, h
            layout = replace(layout, boxes=tuple(boxes))
            before = board(unpack(b.hand))[23:].copy()
            after = before.copy()
            area = np.s_[y : y + h, x : x + width]
            a, z = (im[:, :width] for im in np.hsplit(pair, 2))
            before[area], after[area] = a, z
            self.assertTrue(matches(before, after, layout, step, hover=True))
            for other in ("0p", "5s", "9p", "1p"):
                after[area] = cv2.resize(tile(other)[16:125, 3:77], (width, h))
                self.assertFalse(matches(before, after, layout, step, hover=True))
            red = z.copy()
            red[red.max(axis=2) < 115, 2] = 210
            after[area] = red
            self.assertFalse(matches(before, after, layout, step))

    def test_riichi_disabled_dora_glints_keep_the_original_discard(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/disabled-glint-8p.png"
        strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        b = position("34467m678p34555s0m", dora="7p")
        result = read(b, "打", [2], "4m")
        planner = Planner()
        planner.observe(result, SIZE, 1)
        step = planner.observe(result, SIZE, 1.35)
        layout = result.observation.layout
        boxes = list(layout.boxes)
        boxes[7] = (892, 867, 85, 134)
        ordinary = replace(layout, boxes=tuple(boxes))
        layout = replace(ordinary, enabled=tuple(i in (0, 1, 2, 4) for i in range(14)))
        self.assertEqual(step.index, 2)
        before = board(unpack(b.hand))[23:].copy()
        after = before.copy()
        area = np.s_[867:1001, 892:977]
        for pair in np.vsplit(strip, 2):
            a, z = np.hsplit(pair, 2)
            before[area], after[area] = a, z
            self.assertTrue(matches(before, after, layout, step))
            self.assertTrue(matches(after, before, layout, step))
            self.assertFalse(matches(before, after, ordinary, step))
            self.assertFalse(matches(before, after, layout, replace(step, confirm=True)))
            for change in (dict(dora="3s"), dict(warnings=(Issue("count"),))):
                altered = replace(step, move=replace(step.move, before=replace(b, **change)))
                self.assertFalse(matches(before, after, layout, altered))
            for other in ("7p", "0p", "4s", "1z"):
                after[area] = cv2.resize(tile(other)[16:125, 3:77], (85, 134)) * 0.6
                self.assertFalse(matches(before, after, layout, step))
            for overlay in (255, (226, 110, 32), 0):
                after[area] = z
                after[area][55:69, 32:47] = overlay
                self.assertFalse(matches(before, after, layout, step))

    def test_locked_kan_real_row_and_menu(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/locked-kan-4p.png"
        frame = np.full((1009, 1920, 3), 70, np.uint8)
        frame[690:, 240:1560] = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        reader = TableReader()
        self.addCleanup(reader.close)
        obs = reader.read(frame, 1)
        self.assertEqual(obs.board.hand, "30m222444p345s22z4p")
        self.assertEqual(obs.layout.verified, {"杠", "过"})
        # Only the hand and buttons are published. Supply the off-crop state.
        b = replace(
            obs.board,
            round="E",
            seat="S",
            dora="2s",
            remaining=35,
            riichi=(True, False, False, False),
            warnings=(),
        )
        for reply, label, target in (
            (dict(action="暗杠", tile="4p", indices=[5, 6, 7, 13]), "杠", (1000, 761)),
            (dict(action="过", declinedKan=True, indices=[]), "过", (1276, 761)),
        ):
            r = Analysis(replace(obs, board=b), dict(ok=True, **reply))
            if label == "过":
                self.assertEqual(caption(view_data(r)), "跳过 · 不杠")
            p = Planner()
            self.assertIsNone(p.observe(r, SIZE, 1.0))
            step = p.observe(r, SIZE, 1.35)
            self.assertEqual((step.kind, step.label, step.point), ("button", label, target))
            self.assertTrue(matches(frame, frame, obs.layout, step, hover=True))
            lost = frame.copy()
            lost[690:850, 850:1400] = 70
            self.assertFalse(matches(frame, lost, obs.layout, step, hover=True))

    def test_menu_including_red_five_at_three_sizes(self):
        for items in [
            [("2m", "3m"), ("3m", "5m"), ("5m", "6m")],
            [("0m", "5m"), ("5m", "5m")],
            [("1z",), ("2z",)],
            [("5s", "6s"), ("0s", "6s")],
        ]:
            for width in (1920, 1280, 960):
                a = choices(items)
                a = cv2.resize(
                    a, (width, round(width * a.shape[0] / 1920)), interpolation=cv2.INTER_AREA
                )
                data = recognize_frame(a)
                self.assertFalse(data["choice_uncertain"])
                self.assertEqual([g.tiles for g in data["choices"]], items)
                self.assertEqual(data["hand"], "235567m444p2347s")

    def test_partial_choice_cannot_trigger_discard(self):
        data = recognize_frame(choices([("2m", "3m")]))
        self.assertTrue(data["choice_uncertain"])
        self.assertFalse(data["choices"])

    def test_shaded_tiles_are_disabled(self):
        f = self.img
        for i, (x, y, w, h) in enumerate(recognize_frame(f)["boxes"]):
            if i != 3:
                f[y : y + h, x : x + w] = np.uint8(f[y : y + h, x : x + w] * 0.57)
        result = recognize_frame(f)
        self.assertEqual(result["hand"], position().hand)
        self.assertEqual(result["enabled"], tuple(i == 3 for i in range(14)))

    def test_placeholder_or_changed_frame_rejected(self):
        for current in [
            None,
            np.zeros_like(self.img),
            self.img[20:],
            board(unpack("234099m234p4s222z2s"))[23:],
        ]:
            self.assertFalse(
                matches(self.img, current, self.r.observation.layout, self.a, hover=True)
            )
        for area in [
            (slice(860, 1005), slice(525, 625)),
            (slice(242, 503), slice(785, 1134)),
            (slice(700, 819), slice(932, 1428)),
        ]:
            f = self.img.copy()
            f[area] = 210
            self.assertFalse(matches(self.img, f, self.r.observation.layout, self.a, hover=True))

    def test_lift_after_move_and_unexpected_darkening(self):
        before = self.img
        current = before.copy()
        x, y, w, h = recognize_frame(before)["boxes"][3]
        current[y : y + h, x : x + w] = [90, 45, 20]
        current[y - 45 : y + h - 45, x : x + w] = before[y : y + h, x : x + w]
        args = self.r.observation.layout, self.a
        self.assertTrue(matches(before, before, *args))
        self.assertFalse(matches(before, current, *args))
        self.assertTrue(matches(before, current, *args, hover=True))
        current[y - 45 : y + h - 45, x : x + w] = np.uint8(
            current[y - 45 : y + h - 45, x : x + w] * 0.55
        )
        self.assertFalse(matches(before, current, *args, hover=True))

    def test_all_button_features_match_their_own_label(self):
        for k, v in patterns().items():
            field = np.full((105, 578), 70, np.uint8)
            h, w = v.shape
            field[22 : 22 + h, 180 : 180 + w] = v
            res = button_matches(cv2.resize(field, None, fx=1 / 0.46, fy=1 / 0.46))
            self.assertGreater(res[k][0], 0.82)
            self.assertEqual(max(res, key=lambda x: res[x][0]), k)
            self.assertFalse(
                [name for name, (value, _) in res.items() if name != k and value > 0.65]
            )

    def test_missing_or_duplicate_cells_cannot_authorize_a_menu(self):
        for extra in ["吃", "碰"]:
            field = np.full((290, 1372), 74, np.uint8)
            for x, y, key in [(866, 193, "过"), (604, 193, "吃"), (866, 75, extra)]:
                raw = cv2.resize(patterns()[key], None, fx=1 / 0.46, fy=1 / 0.46)
                h, w = raw.shape
                field[y - h // 2 : y - h // 2 + h, x - w // 2 : x - w // 2 + w] = raw
            marks, _, uncertain = read_menu(cv2.cvtColor(field, cv2.COLOR_GRAY2BGR), field)
            self.assertIn("过", marks)
            self.assertTrue(uncertain)
        blank = np.full_like(field, 72)
        self.assertIsNone(read_menu(cv2.cvtColor(blank, cv2.COLOR_GRAY2BGR), blank))

    def test_covered_skip_must_not_drop_upper_controls(self):
        for x in (604, 866):
            field = np.full((290, 1372), 74, np.uint8)
            for cx, cy, key in [(604, 193, "杠"), (342, 193, "碰"), (x, 75, "吃")]:
                raw = cv2.resize(patterns()[key], None, fx=1 / 0.46, fy=1 / 0.46)
                h, w = raw.shape
                field[cy - h // 2 : cy - h // 2 + h, cx - w // 2 : cx - w // 2 + w] = raw
            self.assertEqual(
                read_menu(cv2.cvtColor(field, cv2.COLOR_GRAY2BGR), field),
                ({}, frozenset(), True),
            )

    def test_upper_row_appears_during_aim(self):
        b = position("19m19p19s1234z5678m", actions=("流局", "过"))
        result = read(b, "流局", [], None)
        planner = Planner()
        planner.observe(result, SIZE, 1)
        step = planner.observe(result, SIZE, 1.25)
        self.assertIsNotNone(step)
        img = board(unpack(b.hand))[23:].copy()
        layout = result.observation.layout
        self.assertTrue(matches(img, img, layout, step))
        for x in (1009, 1276):
            different = img.copy()
            different[600:682, x - 92 : x + 92] = [40, 197, 237]
            self.assertFalse(matches(img, different, layout, step, hover=True))
