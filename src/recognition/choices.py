"""Find the floating tile rows offered after a call, using client pixels only."""

from statistics import median

import cv2
import numpy as np
from core.contracts import Choice

from .tiles import _match, _orient, paper_visible


def countdown(frame):
    """Look for a pale main digit and the slanted gold plus in the time bank.

    This is a screen landmark, not an overtime token or a button.
    """
    height, width = frame.shape[:2]
    s = min(height, width * 9 / 16)
    if s < 320:
        return False
    cx, cy = round(width / 2 + 0.595 * s), round(height / 2 + 0.275 * s)
    dx, dy = round(0.023 * s), round(0.030 * s)
    crop = frame[cy - dy : cy + dy, cx - dx : cx + dx]
    b, g, r = cv2.split(crop.astype(np.int16))
    gold = (r > 194) & (g > 112) & (r - g > 10) & (g - b > 45)
    if not 0.09 < gold.mean() < 0.31:
        return False
    x, y, w, h = cv2.boundingRect(gold.astype(np.uint8))
    if not (0.023 * s < w < 0.040 * s and 0.032 * s < h < 0.051 * s):
        return False
    cross = gold[y : y + h, x : x + w].astype(np.float32)
    ink = cv2.resize(cross, (10, 10), interpolation=cv2.INTER_AREA)
    if not (
        ink[4:6].mean() > 0.69
        and ink[:4, 5:7].mean() > 0.58
        and ink[6:, 3:5].mean() > 0.58
        and ink[:4, :3].mean() < 0.09
        and ink[6:, 7:].mean() < 0.09
    ):
        return False
    digit = frame[
        cy - round(0.062 * s) : cy + dy, cx - round(0.101 * s) : cx - round(0.028 * s)
    ]
    paper = (digit.min(axis=2) > 158) & (np.ptp(digit, axis=2) < 42)
    return bool(0.13 < paper.mean() < 0.59)


def bright_face(frame, box):
    """Check for unshaded paper on a face, including a pink hover tint."""
    x, y, w, h = box
    sample = frame[y + h // 12 : y + h - h // 12 : 2, x + w // 12 : x + w - w // 12 : 2]
    if sample.size == 0:
        return False
    paper = np.min(sample, axis=2)
    # A moving white reflection can cover a third of a disabled red five.
    # Require some normal paper, not only blown-out highlight pixels.
    shaded = (paper >= 107) & (paper < 149) & (np.ptp(sample, axis=2) < 16)
    return bool(np.mean(paper >= 160) > 0.29 and np.mean(shaded) < 0.26)


def read_choices(im, boxes, hand, scale):
    """Return whole unambiguous groups only. Never infer a missing face.

    The choices are upright tiles, smaller than the hand. They form a row
    near the horizontal center, well above the hand and below the rivers.
    A plausible but incomplete row blocks a normal discard.
    """
    edge = median(b[1] for b in hand)
    center = im.shape[1] * 0.5
    options = []
    for b in boxes:
        x, y, w, h = b
        if not (
            0.047 * scale < w < 0.103 * scale
            and 0.079 * scale < h < 0.157 * scale
            and 1.18 < h / w < 1.84
            and abs(x + 0.5 * w - center) < 0.59 * scale
            and 0.073 * scale < edge - (y + 0.5 * h) < 0.289 * scale
            and y + h < edge - 0.012 * scale
            and bright_face(im, b)
            and paper_visible(im, b)
        ):
            continue
        options.append(b)
    options.sort()
    if not options:
        return (), False
    # A pale countdown digit can look like a single face at the far right.
    # Never remove part of a possible row, even if it is partly obscured.
    if len(options) == 1:
        x, y, w, h = options[0]
        if (
            0.476 * scale < x + w / 2 - center < 0.563 * scale
            and 0.052 * scale < w < 0.073 * scale
        ):
            patch = im[y : y + h, x : x + w]
            rim = max(2, round(w * 0.08))
            # A 2 or 3 can span the bottom edge above the yellow 切宝 badge.
            # Require both exposed sides and independent evidence of the
            # adjacent time bank before exempting that specific digit.
            blue, green, red = np.moveaxis(patch.astype(np.int16), -1, 0)
            felt = (blue > red + 32) & (green > red + 10) & (red < 98)
            if (
                felt[:, :rim].mean() > 0.36
                and felt[:, -rim:].mean() > 0.36
                and np.mean(patch.min(2) > 158) < 0.59
                and (
                    felt[-rim:, :].mean() > 0.35
                    or (
                        abs(x + w / 2 - center - 0.530 * scale) < 0.015 * scale
                        and abs(y + h / 2 - im.shape[0] / 2 - 0.258 * scale) < 0.015 * scale
                        and h < 0.103 * scale
                        and felt[:rim, :].mean() > 0.22
                        and countdown(im)
                    )
                )
            ):
                return (), False
    if not 2 <= len(options) <= 16:
        return (), True

    mid = median(y + 0.5 * h for x, y, w, h in options)
    width = median(b[2] for b in options)
    height = median(b[3] for b in options)
    if abs((options[0][0] + options[-1][0] + options[-1][2]) * 0.5 - center) > 0.145 * scale:
        return (), True
    groups = [[]]
    prev = None
    for b in options:
        x, y, w, h = b
        if (
            abs(y + 0.5 * h - mid) > 0.14 * height
            or abs(w - width) > 0.18 * width
            or abs(h - height) > 0.16 * height
        ):
            return (), True
        if prev is not None:
            gap = x - prev
            if gap < 0 or gap > 2.7 * width:
                return (), True
            if gap >= 0.165 * width:
                groups.append([])
        groups[-1].append(b)
        prev = x + w
    # An evenly spaced row without any group separator is ambiguous.
    if not 2 <= len(groups) <= 6 or any(len(g) > 4 for g in groups):
        return (), True
    result = []
    for group in groups:
        codes = []
        for box in group:
            tile, score = _match(_orient(im, box))
            if score < 0.77:
                return (), True
            codes.append(tile)
        result.append(Choice(tuple(codes), tuple(group)))
    return tuple(result), False
