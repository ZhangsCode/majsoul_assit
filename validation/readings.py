"""Regression tests for the two independent HUD regions on four-player tables."""

import cv2
import numpy as np

from data import CASES, DATA, frame, read, resize
from recognition import scoreboard as digits
from recognition.table import _hand_boxes, _boxes


def check_crops():
    ref = CASES["wind-detail"]
    b = ref["board"]
    result = digits.read_scoreboard(frame("wind-detail"), **ref["crop"])
    assert result == (
        b["round"],
        b["seat"],
        b["handNumber"],
        b["remaining"],
        tuple(b["points"]),
    ), result
    crop = read(DATA / "details/sticks-one.png")
    assert digits.read_counters(crop) == (0, 1)
    # Test the red stick with the real one glyph from the other position.
    other = crop.copy()
    other[267:342, 225:282] = crop[267:342, 500:557]
    assert digits.read_counters(other) == (1, 1)
    other[267:342, 225:282] = 0
    assert digits.read_counters(other) == (None, 1)
    # Missing red dot or a blank crop cannot establish either count.
    other = crop.copy()
    other[286:321, 104:137] = 240
    assert digits.read_counters(other) == (None, None)
    assert digits.read_counters(np.zeros_like(crop)) == (None, None)
    blank = np.zeros((1000, 1800, 3), np.uint8)
    assert all(v is None for v in digits.read_table_info(blank, 1000, 0).values())
    base = frame("chi")
    _, scale, top = _hand_boxes(base, _boxes(base))
    # A real 1 in the left position cannot be combined with scores still summing to 100k.
    original = frame("nine-terminals")
    base[118:170, 96:133] = original[118:170, 223:260]
    mismatch = digits.read_table_info(base, scale, top)
    assert mismatch["riichiSticks"] == 1 and mismatch["points"] is None, mismatch
    base[370:430, 902:1018] = 0
    assert digits.read_scoreboard(base, scale, top)[-1] is None
    print("OK   central crop, red/black sticks, covered fields and payment mismatch", flush=True)


def check_digits():
    strip = digits.counter_strip(read(DATA / "details" / "sticks-one.png"))
    for i in range(2):
        offset = 51 + 127 * i
        for n in range(2, 10):
            # Slightly different slant, size and stroke from the bundled prototypes.
            glyph = np.zeros((40, 45), np.uint8)
            cv2.putText(
                glyph, str(n), (5, 33), cv2.FONT_HERSHEY_SIMPLEX, 1.17, 255, 4, cv2.LINE_AA
            )
            glyph = cv2.warpAffine(glyph, np.float32([[1, -0.22, 9], [0, 1, 0]]), (45, 40))
            raw = strip.copy()
            patch = raw[:, offset : offset + 55]
            patch[:] = 0
            patch[4:36, 2:22] = cv2.resize(glyph[:, 5:31], (20, 32))
            assert digits.number(digits.counter_cells(raw, i), "stick") == n, (i, n)
        for n in (10, 11):
            raw = strip.copy()
            patch = raw[:, offset : offset + 55]
            patch[:] = 0
            for j, c in enumerate(str(n)):
                start = 51 + int(c) * 127
                slot = patch[:, 23 * j : 23 * j + 29]
                slot[:] = np.maximum(slot, strip[:, start : start + 29])
            assert digits.number(digits.counter_cells(raw, i), "stick") == n, (i, n)
    # Regroup real digits, including a centred zero, in all four rotations.
    source = frame("chi")
    _, scale, top = _hand_boxes(source, _boxes(source))
    _, _, aligned = digits.register_board(source, scale, top)
    gold, _ = digits.masks(aligned)
    for i, (x, y, right, bottom, mid, pitch) in enumerate(digits.POINT_AREAS):
        bank = {
            d: c.copy()
            for d, c in zip(str(CASES["chi"]["board"]["points"][i]), digits.score_cells(gold, i))
        }
        for n in (0, 200, 2000, 20000):
            im = np.zeros_like(gold)
            roi = np.rot90(im[y:bottom, x:right], -i)
            for k, d in enumerate(str(n)):
                a = round(mid + (k - len(str(n)) / 2) * pitch)
                b = round(mid + (k + 1 - len(str(n)) / 2) * pitch)
                roi[:, a:b] = cv2.resize(bank[d], (b - a, roi.shape[0]))
            assert digits.number(digits.score_cells(im, i), "score") == n, (i, n)
    print("OK   20 synthetic counter and 16 rotated score checks", flush=True)


def check_scales():
    count = 0
    for name, case in CASES.items():
        if "crop" in case:
            continue
        ref = case["board"]
        for title in (False, True):
            image = frame(name, title=title)
            for width in (2560, 1920, 1600, 1440, 1366, 1280, 1100, 960, 854, 800):
                pic = resize(image, width)
                _, scale, top = _hand_boxes(pic, _boxes(pic))
                data = digits.read_table_info(pic, scale, top)
                data["points"] = list(data["points"]) if data["points"] else None
                for key in (
                    "round",
                    "seat",
                    "handNumber",
                    "remaining",
                    "points",
                    "riichiSticks",
                    "honba",
                ):
                    assert data[key] == ref[key], (name, width, title, key, ref[key], data[key])
                assert data["eastOnly"] is True, (name, width, title, "room")
                count += 1
    print(
        f"OK   {count} scoreboard and stick readings across ten widths, with and without title bars",
        flush=True,
    )
