"""Use the highlighted discard or a short, uninterrupted river history."""

import cv2
import numpy as np
from core.contracts import Issue, unpack


def _pointed_rim(im, box, scale):
    """A dim side discard can straddle two faces. Require the tip AND two side rails."""
    x, y, w, h = box
    center = x + w / 2
    left = max(0, round(center - 0.032 * scale))
    top = max(0, round(y - 0.041 * scale))
    cut = im[top : y - round(0.003 * scale), left : round(center + 0.032 * scale)]
    if not cut.size:
        return False
    b, g, r = cv2.split(cut.astype(np.int16))
    cyan = (g >= 108) & (g >= b - 29) & (g - r >= 27) & (b - r >= 11)
    # The centre of the pointer changes from cyan to pale yellow-green
    # during the bright half of the pulse. Both require the same geometry.
    lime = (g > 218) & (g - b > 12) & (g - r > 18) & (b > 118) & (r > 136)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(
        (cyan | lime).astype(np.uint8), connectivity=8
    )
    for index, (dx, dy, width, height, _) in enumerate(stats[1:], 1):
        if not (
            0.020 < width / scale < 0.036
            and 0.009 < height / scale < 0.022
            and 0.017 < (y - top - dy) / scale < 0.037
            and abs(left + dx + width / 2 - center) < 0.012 * scale
            and 1.35 < width / height < 2.55
        ):
            continue
        triangle = labels[dy : dy + height, dx : dx + width] == index
        base, middle, tip = (a.mean() for a in np.array_split(triangle, 3))
        if not (base > 0.66 and base > middle > tip and tip < 0.46):
            continue
        # The light falls on the table below the printed face. Adjacent
        # tiles often hide the top and bottom edges of this rectangle.
        gap = max(3, round(0.016 * scale))
        yy = y + round(0.41 * h)
        patch = im[yy : y + h + round(0.018 * scale), x - gap : x + w + gap]
        if not patch.size:
            continue
        b, g, r = cv2.split(patch.astype(np.int16))
        lit = (g > 121) & (b > 96) & (g - r > 35) & (g - b > -21)
        rails = (lit[:, :gap], lit[:, -gap:])
        if all(
            np.any(side, axis=1).mean() >= 0.53 and 0.055 < side.mean() < 0.87 for side in rails
        ):
            return True
    return False


def _shared_right_rim(im, current, previous, scale, *, declaration=False):
    """A single lit frame can extend down into the preceding right-side tile."""
    x, y, w, h = current
    px, py, pw, ph = previous
    ordinary = (
        0.060 < w / scale < 0.088
        and abs(px - x) + abs(pw - w) < 0.016 * scale
        and 0.026 < (py - y) / scale < 0.046
    )
    # A declaration is turned through 90 degrees. The rim stays centered
    # over the column even though the visible face is narrower and taller.
    turned = (
        declaration
        and 0.044 < w / scale < 0.061
        and 0.060 < pw / scale < 0.088
        and 0.64 < w / pw < 0.86
        and 0.038 < (py - y) / scale < 0.058
        and abs(px + pw / 2 - x - w / 2) < 0.010 * scale
    )
    if not (ordinary or turned) or abs(py - y - h) >= 0.009 * scale:
        return False
    gap = max(3, round(0.020 * scale))
    # Both rails must span the join, then disappear before the bottom
    # edge of the previous tile. Two separate frames fail this check.
    above = y + round(0.35 * h)
    lower = py + round(0.45 * ph)
    bottom = py + ph
    patch = im[above : bottom + gap, x - gap : px + pw + gap]
    if (
        patch.shape[:2] != (bottom + gap - above, px + pw - x + 2 * gap)
        or not above < lower < bottom
    ):
        return False
    b, g, r = cv2.split(patch.astype(np.int16))
    lit = (g > 121) & (b > 96) & (g - r > 35) & (g - b > -21)
    rails = [lit[:, :gap], lit[:, -gap:]]
    if turned:
        # Follow the narrowing sides of the rotated face only above the
        # joint. The previous tile's printed bamboo must never count as glow.
        right = lit[:, w + gap :].copy()
        right[py - above :, : max(0, px + pw - x - w)] = False
        rails[1] = right
    for rail in rails:
        if np.any(rail[: lower - above], axis=1).mean() < 0.87:
            return False
        if np.any(rail[bottom - above :], axis=1).mean() > 0.12:
            return False
    return True


def _rim_score(im, box, scale, neighbors=()):
    """Score a glowing frame around, never the ink inside, a discard.

    Adjacent tiles hide part of the halo. Two extended edges are enough,
    whereas a nearby green effect or the arrow above a tile is insufficient.
    """
    x, y, w, h = box
    gap = max(4, round(scale * 0.022))
    x0, y0 = max(0, x - gap), max(0, y - gap)
    area = im[y0 : y + h + gap, x0 : x + w + gap]
    b, g, r = cv2.split(area)
    bright = (g > 207) & (cv2.subtract(g, r) > 35) & (cv2.subtract(g, b) > 12)
    # During the fade, the table shows through the cyan rim. Require the
    # blue component too, so the olive-green tile base cannot cast a vote.
    dim = (g > 135) & (b > 108) & (cv2.subtract(g, r) > 38) & (cv2.subtract(g, b) > 3)
    mask = bright | dim
    # In a narrow river, the border search can extend into the middle of
    # a neighboring bamboo tile. Exclude its printed face, preserve the rim.
    inset = max(1, round(0.003 * scale))
    for nx, ny, nw, nh in neighbors:
        if (nx, ny, nw, nh) == tuple(box):
            continue
        left, right = nx - x0 + inset, nx - x0 + nw - inset
        upper, lower = ny - y0 + inset, ny - y0 + nh - inset
        if right > 0 and lower > 0 and upper < mask.shape[0] and left < mask.shape[1]:
            mask[max(0, upper) : lower, max(0, left) : right] = False
    # A green table skin fills the background, whereas a lit frame is
    # localized to the tile. Do not count the background as four edges.
    pixels = np.count_nonzero(mask)
    if pixels < w * h * 0.047 or pixels > mask.size * 0.45:
        return 0.0
    outside = np.r_[mask[0], mask[-1], mask[:, 0], mask[:, -1]]
    if outside.mean() > 0.57:
        return 0.0
    x, y = x - x0, y - y0
    k = max(1, round(scale * 0.003))
    edges = (
        mask[: y + k, x : x + w],
        mask[y + h - k :, x : x + w],
        mask[y : y + h, : x + k].T,
        mask[y : y + h, x + w - k :].T,
    )
    coverage = sorted((np.any(edge, axis=0).mean() for edge in edges), reverse=True)
    weight = sum(np.count_nonzero(edge) for edge in edges) / max(1, w * h)
    if coverage[0] < 0.48 or coverage[1] < 0.23 or weight < 0.046:
        return 0.0
    return weight * (coverage[0] + coverage[1])


def _outer_left_rim(im, box, scale):
    """The exposed bevel puts a late left discard's bottom rail below the usual crop."""
    x, y, w, h = box
    if not (0.062 < w / scale < 0.086 and 0.029 < h / scale < 0.048):
        return False
    pad = round(0.023 * scale)
    near, far = round(0.017 * scale), round(0.043 * scale)
    if x < pad or y < 0 or x + w > im.shape[1] or y + h + far > im.shape[0]:
        return False
    patch = im[y : y + h + far, x - pad : x + w]
    blue, green, red = cv2.split(patch.astype(np.int16))
    lit = (green > 135) & (blue > 108) & (green - red > 38) & (green - blue > 3)
    bottom = lit[h + near : h + far, pad:]
    side = lit[h // 3 : h + near, : pad + 1]
    return (
        bottom.any(axis=0).mean() > 0.72
        and side.any(axis=1).mean() > 0.76
        and side[:, :2].mean() < 0.10
        and bottom[-2:].mean() < 0.18
        and bottom.mean() < 0.74
    )


def glow_evidence(im, d):
    """Return (source, conflict). Never silently promote an earlier tile."""
    candidates = []
    s = (im.shape[1] * 0.5 - d["boxes"][0][0]) / 0.682
    for seat in (1, 2, 3):
        river = unpack(d["rivers"][seat])
        rects = d["river_boxes"][seat]
        for i, rect in enumerate(rects):
            score = _rim_score(im, rect, s, rects)
            if (
                seat == 3
                and i == 17
                and len(rects) == 18
                and not score
                and _outer_left_rim(im, rect, s)
            ):
                score = 0.55
            if seat in (1, 3) and _pointed_rim(im, rect, s):
                # A shared vertical glow illuminates the neighbor, but only
                # the discard has the small downward triangle centered above.
                score = max(score, 0.55)
            if score:
                candidates.append((score, seat, i, len(river) == len(rects)))
    if not candidates:
        return None, False
    candidates.sort(reverse=True)
    score, seat, pos, aligned = candidates[0]
    if not aligned or pos != len(d["river_boxes"][seat]) - 1:
        return None, True
    if len(candidates) > 1 and candidates[1][0] > 0.54 * score:
        # A pointer by itself must never suppress a conflicting source.
        rects = d["river_boxes"][seat]
        if not (
            seat == 1
            and pos > 0
            and candidates[1][1:3] == (seat, pos - 1)
            and (len(candidates) == 2 or candidates[2][0] <= 0.54 * score)
            and _pointed_rim(im, rects[pos], s)
            and not _pointed_rim(im, rects[pos - 1], s)
            and _shared_right_rim(
                im,
                rects[pos],
                rects[pos - 1],
                s,
                declaration=d.get("riichiAt", [None] * 4)[seat] == pos,
            )
        ):
            return None, True
    return dict(seat=seat, tile=unpack(d["rivers"][seat])[-1]), False


def highlighted(im, d):
    return glow_evidence(im, d)[0]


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
        self.observed_at = 0
        self.offer = None

    def update(self, data, stamp, *, glow=None, conflict=False):
        """Keep evidence through a pulse only for the exact same action window."""
        changed = self._changed(data, stamp)
        actions = frozenset(data["actions"])
        window = (
            tuple(data["rivers"]),
            data["hand"],
            tuple(data["melds"]),
            tuple(data.get("calls", ())),
            data.get("round"),
            data.get("seat"),
            data.get("handNumber"),
            data.get("honba"),
            tuple(data.get("riichi", ())),
            data.get("dora"),
            actions,
        )
        if self.offer != window:
            self.last = None
        self.offer = window
        if (
            conflict
            or (glow and changed and glow != changed)
            or not actions.intersection(("吃", "碰", "杠", "荣和"))
        ):
            self.last = None
            return None
        fresh = glow or changed
        if fresh:
            self.last = fresh.copy()
            self.observed_at = stamp
        if not self.last or not 0 <= stamp - self.observed_at <= 1.45:
            self.last = None
            return None
        seat, tile = self.last["seat"], self.last["tile"]
        river = unpack(data["rivers"][seat])
        if river[-1:] != [tile] or not valid_source(unpack(data["hand"]), seat, tile, actions):
            self.last = None
            return None
        issues = (Issue(**w) if isinstance(w, dict) else w for w in data.get("warnings", ()))
        if any(
            w.kind == "river" and w.seat == seat and (not w.indices or len(river) - 1 in w.indices)
            for w in issues
        ):
            self.last = None
            return None
        return self.last.copy()

    def _changed(self, data, stamp):
        rivers = [unpack(v) for v in data["rivers"]]
        prev = self.previous
        self.previous = (
            rivers,
            data["hand"],
            tuple(data["melds"]),
            data.get("round"),
            data.get("seat"),
            data.get("handNumber"),
            data.get("honba"),
            data.get("dora"),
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
            return dict(seat=i, tile=rivers[i][-1])
        return None
