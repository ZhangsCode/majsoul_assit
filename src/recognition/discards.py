"""Look for the separated draw at the instant the new river tile lands.

No face is reconstructed for an opponent. A blue, vacated draw pocket and a green
tile back are positive observations. Moving arms, unsupported skins and late
screenshots are deliberately inconclusive.
"""

import numpy as np


def separate_draw(boxes):
    if len(boxes) < 2:
        return False
    x, _, w, _ = boxes[-2]
    return 0.16 * w < boxes[-1][0] - x - w < 0.56 * w


def _back(patch):
    if patch.size == 0:
        return None
    b, g, r = patch.astype(np.int16).transpose(2, 0, 1)
    if ((g > 84) & (g - b > 26) & (g - r > 2) & (g - r < 45) & (r > 57)).mean() > 0.68:
        return True
    if ((b > 49) & (b - g > 17) & (g - r > 7) & (r < 106)).mean() > 0.74:
        return False
    return None


def _paper(patch):
    if patch.size == 0:
        return None
    pale = ((patch.min(2) > 141) & (np.ptp(patch, axis=2) < 56)).mean()
    if pale > 0.23:
        return True
    # The left river is in shadow. Its felt is less saturated than the
    # corners by the players, where the stricter pocket test is used.
    b, g, r = patch.astype(np.int16).transpose(2, 0, 1)
    felt = (b > 54) & (b - g > 5) & (g - r > 8) & (b - r > 29)
    return False if felt.mean() > 0.60 and pale < 0.06 else None


def _raised(im, rect):
    x, y, w, h = rect
    if y < h // 4 or x < 0 or x + w > im.shape[1] or y + h > im.shape[0]:
        return None

    # A raised face protrudes above the aligned row and leaves space underneath.
    def white(a, b):
        roi = im[y + round(a * h) : y + round(b * h), x + w // 10 : x + 9 * w // 10]
        if not roi.size:
            return 0
        return ((roi.min(2) > 155) & (np.ptp(roi, axis=2) < 43)).mean()

    if white(-0.19, -0.07) > 0.45 and white(0.79, 0.93) < 0.15:
        return True
    if white(-0.19, -0.07) < 0.1 and white(0.05, 0.21) < 0.13 and white(0.79, 0.93) < 0.13:
        return False
    return None


def _pocket(seat, groups):
    # Centres along the three foreshortened rows, in 1009-high client pixels.
    # Every exposed group shortens the concealed row by three positions.
    if seat == 2:
        return 701 + groups * 131, 45
    if seat == 1:
        y = (182, 283, 397, 525, 669)[groups]
        return 1498 + 0.31 * y, y
    y = (586, 455, 340, 237, 149)[groups]
    return 415 - 0.29 * y, y


class DiscardMotion:
    """Evidence for one analysis tick only. History is newest first."""

    def __init__(self, frame, history, data):
        self.frame = frame
        self.history = []
        for im in history:
            if im.shape != frame.shape or im.dtype != frame.dtype:
                break
            self.history.append(im)
        self.data = data

    def own(self, hand, discarded, previous_boxes):
        # Only a lift followed by the physical slot becoming empty can
        # distinguish identical tiles. Hovering over a tile is insufficient.
        boxes = self.data.get("boxes", ())
        if (
            not previous_boxes
            or len(previous_boxes) != len(hand)
            or not separate_draw(previous_boxes)
            or len(boxes) + 1 != len(hand)
        ):
            return None
        if any(
            abs(old[0] - new[0]) > new[2] * 0.10 or abs(old[2] - new[2]) > new[2] * 0.12
            for old, new in zip(previous_boxes, boxes)
        ):
            return None
        x, _, w, _ = previous_boxes[-1]
        _, y, _, h = boxes[-1]
        matched = set()
        for i, (tile, box) in enumerate(zip(hand, [*boxes, (x, y, w, h)])):
            if tile != discarded:
                continue
            vacant = False
            for im in (self.frame, *self.history):
                state = _raised(im, box)
                if state is True and vacant:
                    matched.add(i == len(boxes))
                vacant = state is False
        return matched.pop() if len(matched) == 1 else None

    def opponent(self, seat, groups, pos):
        data = self.data
        if not 0 <= groups <= 4 or seat not in (1, 2, 3) or len(self.history) < 2:
            return None
        boxes = data.get("river_boxes", ((),) * 4)[seat]
        if len(boxes) != pos + 1:
            return None
        x, y, w, h = boxes[pos]
        # On the left the previous tile's bevel occludes the top quarter of
        # the vacant cell. Anchor on its lower half instead.
        band = (
            slice(y + 2 * h // 5, y + 4 * h // 5)
            if seat == 3
            else slice(y + h // 7, y + 2 * h // 3)
        )
        paper = (band, slice(x + w // 7, x + 6 * w // 7))
        scale = data["table_scale"] / 1009
        px, py = _pocket(seat, groups)
        u = round(self.frame.shape[1] / 2 + (px - 960) * scale)
        v = round(data["table_top"] + py * scale)
        d = max(4, round(10 * scale))
        if u < d or v < d or u + d >= self.frame.shape[1] or v + d >= self.frame.shape[0]:
            return None
        pocket = (slice(v - d, v + d), slice(u - d, u + d))
        series = []
        for im in (self.frame, *self.history):
            series.append((_paper(im[paper]), _back(im[pocket])))
        return from_motion(series)


def from_motion(series):
    """Pin the observation to a newly occupied river slot, before sorting closes the gap."""
    if not series or series[0][0] is not True:
        return None
    first = 0
    while first + 1 < len(series) and series[first + 1][0] is True:
        first += 1
    before = series[first + 1 :]
    if not any(visible is False for visible, _ in before):
        return None
    if sum(slot is True for _, slot in before) < 2:
        return None
    # If the draw is still separated when the discard lands it came from the hand.
    if any(slot is True for _, slot in series[: first + 1]):
        if any(slot is False for _, slot in series[: first + 1]):
            return None
        return False
    # A moving arm can cover the pocket. Require a positive view of the empty
    # table there before the discard lands, following a previously occupied slot.
    if any(slot is False for _, slot in series[: first + 1]):
        for i, (paper, slot) in enumerate(before[:5]):
            if slot is False and paper is False:
                if (
                    all(s is not True for _, s in before[:i])
                    and sum(s is True for _, s in before[i + 1 :]) >= 2
                ):
                    return True
    return None
