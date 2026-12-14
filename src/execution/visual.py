"""Compare the actual live pixels with the analysis immediately before dispatch."""

from statistics import median

import cv2
import numpy as np


def _red_ink(tile):
    # Subtract the paper tint. A hovered normal five may turn pink but
    # must retain its dark strokes, unlike a red five with the same shape.
    g = tile[:, :, 1].astype(np.int16)
    tint = tile[:, :, 2].astype(np.int16) - g
    paper = g > int(g.max()) - 26
    return np.mean(tint > np.median(tint[paper]) + 44)


def _piece(before, current, box, slide=0, bright=False, limit=0.84, colors=None):
    """Allow vertical hover travel, but never search left or right for a substitute."""
    x, y, w, h = box
    u, v = max(1, w // 10), max(1, h // 10)
    x, y, w, h = x + u, y + v, w - 2 * u, h - 2 * v
    if min(h, w) < 6 or x < 0 or y < 0 or x + w > before.shape[1] or y + h > before.shape[0]:
        return False
    patch = before[y : y + h, x : x + w]
    check = current[y : y + h, x : x + w]
    if colors is not None:
        prior, live = colors
        if not np.array_equal(prior[y : y + h, x : x + w], live[y : y + h, x : x + w]):
            # Verify color at the best vertical alignment too. Two different
            # physical fives can differ by less than 5 gray levels on average.
            offset = 0
            if slide and np.std(patch) > 6:
                y0 = max(0, y - slide)
                search = current[y0 : y + h + slide, x : x + w]
                offset = (
                    y0
                    + cv2.minMaxLoc(cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED))[3][1]
                    - y
                )
            a = _red_ink(prior[y : y + h, x : x + w])
            b = _red_ink(live[y + offset : y + h + offset, x : x + w])
            if abs(a - b) > 0.042:
                return False
    if np.mean(cv2.absdiff(patch, check)) <= 6 and (not bright or np.mean(check >= 159) > 0.26):
        return True
    y0 = max(0, y - slide)
    search = current[y0 : y + h + slide, x : x + w]
    if np.std(patch) < 6:
        # White dragon has little texture. A replacement with printed pips,
        # a dimmed back or an overlay cannot pass this near-flat comparison.
        return abs(float(check.mean()) - patch.mean()) < 28 and np.std(check) < 11
    corr = cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED)
    _, score, _, (_, offset) = cv2.minMaxLoc(corr)
    if score < limit:
        return False
    if bright:
        selected = search[offset : offset + h]
        return bool(np.mean(selected >= 159) > 0.26)
    return True


def matches(reference, current, layout, step, *, hover=False):
    """No screen coordinates or image data are retained after the dispatch."""
    if (
        current is None
        or reference is None
        or reference.shape != current.shape
        or len(reference.shape) != 3
        or reference.shape[2] != 3
    ):
        return False
    h, w = current.shape[:2]
    s = min(h, w * 9 / 16)
    old = cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY)
    new = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    low = median(y + bh for x, y, bw, bh in layout.boxes)
    # The scoreboard catches modal layers and page changes outside a tile.
    center = (round(0.5 * w - 0.105 * s), round(low - 0.69 * s), round(0.21 * s), round(0.117 * s))
    if not _piece(old, new, center, limit=0.78):
        return False
    for i, b in enumerate(layout.boxes):
        chosen = i == step.index and step.kind == "hand"
        if not _piece(
            old,
            new,
            b,
            round(0.055 * s) if hover else 0,
            chosen,
            0.86 if chosen else 0.80,
            (reference, current),
        ):
            return False
    if step.kind == "hand":
        # A menu can appear between recognition and dispatch. Exclude the
        # strip directly above the tiles where our training arrows are drawn.
        a = slice(round(low - 0.293 * s), round(low - 0.206 * s))
        b = slice(round(0.5 * w - 0.365 * s), round(0.5 * w + 0.416 * s))
        diff = cv2.absdiff(old[a, b], new[a, b])
        if not diff.size or np.mean(diff > 42) > 0.039:
            return False
    elif step.kind == "button":
        if not _piece(
            old, new, step.box, round(0.01 * s) if hover else 0, limit=0.76 if hover else 0.88
        ):
            return False
        for k, (x, y, t) in layout.marks.items():
            if k == step.label:
                continue
            d = round(0.38 * t)
            if not _piece(old, new, (x - d, y - d, 2 * d, 2 * d), limit=0.77):
                return False
    elif step.kind == "choice":
        if not all(
            _piece(old, new, b, round(0.016 * s) if hover else 0, True, colors=(reference, current))
            for group in layout.choices
            for b in group.boxes
        ):
            return False
    else:
        return False
    return True
