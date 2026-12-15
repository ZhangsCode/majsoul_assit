"""Find the floating tile rows offered after a call, using client pixels only."""

from statistics import median

import numpy as np
from core.contracts import Choice

from .tiles import _match, _orient, paper_visible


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
    # A pale countdown 5 can look like a single face at the far right.
    # Never remove part of a possible row, even if it is partly obscured.
    if len(options) == 1:
        x, y, w, h = options[0]
        if (
            0.476 * scale < x + w / 2 - center < 0.563 * scale
            and 0.052 * scale < w < 0.073 * scale
        ):
            patch = im[y : y + h, x : x + w]
            rim = max(2, round(w * 0.08))
            # An upright card retains bright paper on both edges. A glyph
            # has exposed blue felt on both sides, including the lower edge.
            blue, green, red = np.moveaxis(patch.astype(np.int16), -1, 0)
            felt = (blue > red + 32) & (green > red + 10) & (red < 98)
            if (
                felt[:, :rim].mean() > 0.36
                and felt[:, -rim:].mean() > 0.36
                and felt[-rim:, :].mean() > 0.35
                and np.mean(patch.min(2) > 158) < 0.59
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
