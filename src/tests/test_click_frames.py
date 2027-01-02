"""Synthetic menu and hover frames. No screen sampling or system input."""

from dataclasses import replace
from pathlib import Path
import unittest
import cv2
import numpy as np

from core.contracts import Analysis, unpack
from execution.planner import Planner
from execution.visual import matches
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


class TestClickFrames(unittest.TestCase):
    def setUp(self):
        self.r = read(position())
        p = Planner()
        p.observe(self.r, SIZE, 1)
        self.a = p.observe(self.r, SIZE, 1.35)
        self.img = input_board()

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
