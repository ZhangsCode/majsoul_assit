"""Build synthetic frames from the packaged templates, without sampling a desktop."""

import unittest
from pathlib import Path

import cv2 as cv
import numpy as np
from recognition.actions import decode_labels, patterns
from recognition.table import _compact, recognize_frame
from recognition.winds import read_winds

FACES = Path(__file__).resolve().parents[1] / "recognition" / "templates"


def tile(code):
    raw = (FACES / (code + ".png")).read_bytes()
    return cv.imdecode(np.frombuffer(raw, np.uint8), cv.IMREAD_COLOR)


def board(hand):
    frame = np.full((1032, 1920, 3), [90, 45, 20], np.uint8)
    frame[:23] = 168
    for i, t in enumerate(hand):
        x = 271 + i * 88 + (27 if i == 13 else 0)
        pic = tile(t)
        pic[16:36, 60:78] = 222
        if t == "5z":
            # The reference white dragon has a red V printed nearer the center.
            pic[16:36, 40:57] = 222
        frame[896:1024, x : x + 85] = cv.resize(
            pic[15:127, 2:78], (85, 128), interpolation=cv.INTER_AREA
        )
    frame[74:139, 27:76] = cv.resize(tile("5z")[15:127, 2:78], (49, 65))
    return frame


def mock(groups, flag, w=1920, title=True):
    n = 14 - 3 * len(groups)
    hand = ["1m", "2m", "3m", "4m", "8m", "8m", "2p", "3p", "4p", "6p", "7p"][:n]
    f = board(hand)
    x = 1756

    def put(t, x, y, turn=0):
        if t == "#":
            f[y : y + 68, x : x + 62] = [120, 182, 161]
            f[y : y + 7, x : x + 62] = [191, 212, 202]
            return
        pic = tile(t)
        pic[16:36, 60:78] = 222
        pic = np.rot90(pic[15:127, 2:78], turn)
        a, b = (76, 50) if turn else (62, 68)
        f[y : y + b, x : x + a] = cv.resize(pic, (a, b), interpolation=cv.INTER_AREA)

    for g, k in zip(groups[::-1], flag[::-1]):
        if k == "c":
            data = [("#", False), (g[0], False), (g[1], False), ("#", False)]
        elif k == "x":
            data = [(g[0], False), (g[1], False)]
        elif k == "a":
            data = [(g[0], False), (g[1], True), (g[2], False)]
        else:
            data = [(t, i == 1) for i, t in enumerate(g)]
        for t, r in data[::-1]:
            x -= 79 if r else 65
            put(t, x, 925 if r else 908, int(r))
            if k == "a" and r:
                put(t, x, 873, int(r))
        x -= 3
    if not title:
        f = f[23:]
    return cv.resize(f, (w, round(w * f.shape[0] / 1920)), interpolation=cv.INTER_AREA)


c = ["9p"] * 4
d = ["1z"] * 4
a = ["7m"] * 4
m = ["4s", "5s", "6s"]
z = ["6z"] * 3
k = ["5z"] * 4
cases = [
    ([c], "c"),
    ([d], "c"),
    ([c, m, z], "coo"),
    ([m, c, z], "oco"),
    ([m, z, c], "ooc"),
    ([d, c, m], "cco"),
    ([z, c, d, m], "occo"),
    ([a], "a"),
    ([k], "a"),
    ([m, a, z], "oao"),
    ([c, m, a], "coa"),
    ([c, a, z, k], "caoa"),
    ([k], "o"),
    ([d, m, k], "ooo"),
]


class TestRecognition(unittest.TestCase):
    def test_kan_shapes(self):
        for groups, types in cases:
            for w in (1920, 1280, 960, 800):
                with self.subTest(types=types, width=w, groups=groups):
                    result = recognize_frame(mock(groups, types, w, title=w != 1280))
                    self.assertEqual(result["melds"], [_compact(g) for g in groups])
                    self.assertEqual(result["concealedKan"], [t == "c" for t in types])

    def test_incomplete_kan(self):
        for group in [c, d]:
            r = recognize_frame(mock([group], "x"))
            self.assertFalse(r["melds"])
            self.assertFalse(r["concealedKan"])
            self.assertTrue(any(w.kind == "meld" and w.seat == 0 for w in r["warnings"]))

    def test_37_faces_and_red_fives(self):
        tiles = sorted(p.stem for p in FACES.glob("??.png"))
        self.assertEqual(len(tiles), 37)
        for offset in (0, 14, 28):
            hand = (tiles * 2)[offset : offset + 14]
            for width in (1920, 1280):
                frame = cv.resize(
                    board(hand), (width, round(width * 1032 / 1920)), interpolation=cv.INTER_AREA
                )
                r = recognize_frame(frame)
                self.assertEqual(r["hand"], _compact(hand))
                self.assertEqual(r["dora"], "5z")
                self.assertEqual((r["round"], r["seat"]), (None, None))

    def test_no_ghost_winds(self):
        blank = np.zeros((1009, 1920, 3), np.uint8)
        self.assertEqual(read_winds(blank, 1010, 0), (None, None))
        with self.assertRaises(ValueError):
            recognize_frame(blank)

    def test_actions(self):
        self.assertEqual(set(patterns()), {"吃", "碰", "杠", "过", "立直", "自摸", "荣和", "流局"})
        for label, expected in [
            ("槓", "杠"),
            ("跳過", "过"),
            ("立直", "立直"),
            ("自摸", "自摸"),
            ("榮和", "荣和"),
            ("流局", "流局"),
        ]:
            buttons = decode_labels([dict(text=label, x=10, y=5, w=61 * len(label), h=60)])
            self.assertIn(expected, buttons)
