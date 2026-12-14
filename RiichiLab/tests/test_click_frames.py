"""Synthetic menu and hover frames. No screen sampling or system input."""

import unittest
import cv2
import numpy as np

from core.contracts import unpack
from execution.planner import Planner
from execution.visual import matches
from recognition.actions import button_matches, patterns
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
