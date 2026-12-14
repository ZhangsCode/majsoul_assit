"""Use the highlighted discard or a short, uninterrupted river history."""

import cv2
import numpy as np
from core.contracts import unpack


def highlighted(im, d):
    # Look for the green rectangle immediately around the latest exposed discard.
    candidates = []
    s = (im.shape[1] * 0.5 - d["boxes"][0][0]) / 0.682
    for i in (1, 2, 3):
        river = unpack(d["rivers"][i])
        rects = d["river_boxes"][i]
        if not river or len(rects) != len(river):
            continue
        x, y, w, h = rects[-1]
        gap = max(4, round(s * 0.023))
        crop = im[max(0, y - gap) : y + h + gap + 4, max(0, x - gap) : x + w + gap]
        b, g, r = cv2.split(crop)
        glow = (g > 207) & (cv2.subtract(g, r) > 35) & (cv2.subtract(g, b) > 12)
        n = np.count_nonzero(glow) / max(1, w * h)
        if n > 0.075:
            candidates.append((n, i, river[-1]))
    if not candidates:
        return None
    candidates.sort(reverse=True)
    if len(candidates) > 1 and candidates[1][0] > 0.5 * candidates[0][0]:
        return None
    _, i, t = candidates[0]
    return dict(seat=i, tile=t)


def valid_source(hand, seat, code, actions):
    tiles = [t.replace("0", "5") for t in hand]
    tile = code.replace("0", "5")
    if "碰" in actions and tiles.count(tile) < 2:
        return False
    if "杠" in actions and tiles.count(tile) < 3:
        return False
    if "吃" in actions:
        if seat != 3 or tile[1] == "z":
            return False
        if not any(
            all(str(int(tile[0]) + d) + tile[1] in tiles for d in ds)
            for ds in [(-2, -1), (-1, 1), (1, 2)]
        ):
            return False
    return True


class Timeline:
    def __init__(self):
        self.clear()

    def clear(self):
        self.previous = None
        self.last = None
        self.stamp = 0

    def update(self, data, stamp):
        rivers = [unpack(v) for v in data["rivers"]]
        hand = unpack(data["hand"])
        prev = self.previous
        self.previous = (
            rivers,
            data["hand"],
            tuple(data["melds"]),
            data.get("round"),
            data.get("seat"),
        )
        elapsed = stamp - self.stamp
        self.stamp = stamp
        if not prev or elapsed > 2.25 or elapsed < 0 or self.previous[1:] != prev[1:]:
            self.last = None
            return None
        change = []
        for i in range(4):
            if prev[0][i] == rivers[i]:
                continue
            if i == 0 or len(prev[0][i]) + 1 != len(rivers[i]) or prev[0][i] != rivers[i][:-1]:
                self.last = None
                return None
            change.append(i)
        # Only a continuous set in turn order has an unambiguous last discard.
        if change:
            if change != list(range(min(change), max(change) + 1)):
                self.last = None
                return None
            i = change[-1]
            self.last = dict(seat=i, tile=rivers[i][-1])
        if not self.last or not set(data["actions"]).intersection(("吃", "碰", "杠", "荣和")):
            return None
        if not valid_source(hand, self.last["seat"], self.last["tile"], data["actions"]):
            return None
        return self.last.copy()
