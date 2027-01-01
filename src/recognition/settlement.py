"""Recognize visible Chinese settlement controls, independent of the hand and engine."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from core.contracts import Settlement

CONFIRM = "结算确认"
REWARD = "获得奖励"
AGAIN = "再来一场"
MATCH = "确认再来一场"


@lru_cache(maxsize=1)
def _templates():
    with np.load(Path(__file__).with_name("settlement_features.npz"), allow_pickle=False) as f:
        return dict(f)


@lru_cache(maxsize=128)
def _scaled(name, sx, sy):
    src = _templates()[name]
    return cv2.resize(src, None, fx=sx, fy=sy, interpolation=cv2.INTER_AREA)


class _Page:
    """Use the 1920 x 1009 client as a reference. Locate actual ink within each region."""

    def __init__(self, image):
        self.image = image
        self.h, self.w = image.shape[:2]
        self.scale = min(self.h, self.w * 9 / 16) / 1009

    def region(self, x, y, dx, dy):
        s = self.scale
        u = self.w / 2 + (x - 960) * s
        v = self.h / 2 + (y - 504.5) * s
        left, top = max(0, round(u - dx * s)), max(0, round(v - dy * s))
        return self.image[top : round(v + dy * s), left : round(u + dx * s)], left, top

    def locate(self, name, x, y, *, radius=32, minimum=0.76):
        sy = round(self.scale, 3)
        sx = round(self.w / 1920, 3)
        point = self._find(name, x, y, radius, minimum, sy, sy)
        if point or not 0.90 < sx / sy < 0.985:
            return point
        return self._find(name, x, y, radius, minimum, sx, sy)

    def _find(self, name, x, y, radius, minimum, sx, sy):
        template = _scaled(name, sx, sy)
        h, w = template.shape
        roi, left, top = self.region(
            x, y, radius + w / (2 * self.scale), 40 + h / (2 * self.scale)
        )
        if roi.shape[0] < h or roi.shape[1] < w:
            return None
        gray = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
        if gray.max() < 131:
            return None
        _, score, _, (u, v) = cv2.minMaxLoc(
            cv2.matchTemplate(gray, template, cv2.TM_CCOEFF_NORMED)
        )
        patch = gray[v : v + h, u : u + w]
        if score < minimum or int(patch.max()) - int(patch.min()) < 64:
            # On pale ranking art the warm-white strokes of 终局 can be
            # almost isoluminant with the cool background. Match both glyphs
            # again using proximity to the actual ink colour, never the art.
            if name != "end" or gray.max() < 232:
                return None
            distance = cv2.absdiff(roi, (239, 240, 248, 0)).max(axis=2)
            ink = 10 - np.minimum(distance, 10)
            _, score, _, (u, v) = cv2.minMaxLoc(
                cv2.matchTemplate(ink, template, cv2.TM_CCOEFF_NORMED)
            )
            if score < 0.80 or (ink[v : v + h, u : u + w] >= 6).mean() < 0.10:
                return None
        return left + u + w // 2, top + v + h // 2

    def button(self, point, *, blue=False, wide=False):
        if not point:
            return False
        x, y = point
        dx = round((130 if wide else 106) * self.scale)
        dy = round(27 * self.scale)
        roi = self.image[y - dy : y + dy, x - dx : x + dx]
        if roi.shape[:2] != (2 * dy, 2 * dx):
            return False
        b, g, r = cv2.split(roi.astype(np.int16))
        if blue:
            fill = (b > 95) & (b - r > 39) & (b - g > 21)
        else:
            fill = (r > 178) & (g > 136) & (g - b > 40) & (r > b + 64)
        return fill.mean() > 0.69

    def _dim_hand(self, u, y, dx, dy):
        """Check for dark hand tiles or shorter melds behind an empty rematch slot."""
        strip = self.image[y - 2 * dy : y + 2 * dy, u - dx : u + dx]
        if strip.shape[:2] != (4 * dy, 2 * dx):
            return False
        middle = strip[dy : 3 * dy]
        bright = middle.max(axis=2) > 67
        if (
            not bright.any()
            or middle.max() > 84
            or (np.ptp(middle, axis=2)[bright] > 18).mean() > 0.06
        ):
            return False
        paper = (strip.min(axis=2) >= 48) & (np.ptp(strip, axis=2) <= 16)
        border = max(2, dy // 2)
        columns = (paper[:border].mean(axis=0) > 0.35) & (paper[-border:].mean(axis=0) > 0.35)
        if 0.12 < columns.mean() < 0.96 and bright[:, columns].sum() >= 0.76 * bright.sum():
            return True
        # Open melds are too short to reach the top and bottom of the strip.
        # Require ink on neutral paper, the lower tile edge and the dark table
        # below it in matching columns. Never accept a flat disabled button.
        gray = cv2.cvtColor(strip, cv2.COLOR_BGR2GRAY)
        ink = (gray[dy : 3 * dy] < 40).mean()
        if not 0.06 < ink < 0.35 or paper[dy : 3 * dy].mean() < 0.48:
            return False
        edge = max(1, round(dy / 5))
        face = gray[3 * dy - edge : 3 * dy].mean(axis=0)
        rim = gray[3 * dy + edge : 3 * dy + 2 * edge].mean(axis=0)
        below = gray[-edge:].mean(axis=0)
        tiles = (face > 59) & (rim > 46) & (rim < 60) & (face > rim + 6) & (below < 40)
        return bool(tiles.mean() > 0.55 and bright[:, tiles].sum() >= 0.55 * bright.sum())

    def read(self):
        # The two headings overlap in screen space. Always inspect the upper layer first.
        band, _, _ = self.region(960, 232, 183, 74)
        if band[:, :, 2].max() > 156:
            if self.locate("title", 960, 231):
                ok = self.locate("ok", 793, 741)
                cancel = self.locate("cancel", 1125, 741)
                if (
                    self.button(ok, wide=True)
                    and self.button(cancel, blue=True, wide=True)
                    and abs(ok[1] - cancel[1]) < 9 * self.scale
                    and abs(cancel[0] - ok[0] - 332 * self.scale) < 30 * self.scale
                    and self.locate("question", 965, 541)
                ):
                    return Settlement(MATCH, ok)
                return None
            reward = self.locate("reward", 971, 233, minimum=0.73)
            if reward:
                return Settlement(REWARD, reward)

        # A dim backdrop (including the match prompt) cannot supply a live button.
        if not self.locate("end", 940, 83):
            return None
        ok = self.locate("ok", 1693, 924, radius=108)
        if not self.button(ok):
            return None
        x, y = ok
        again = self.locate("again", 1428, 924, radius=108)
        if again:
            if (
                self.button(again, blue=True)
                and abs(again[1] - y) < 9 * self.scale
                and abs(x - again[0] - 265 * self.scale) < 25 * self.scale
            ):
                return Settlement(AGAIN, again)
            return None

        # A covered, sliding or disabled blue button must never turn into "confirm".
        u = x - round(265 * self.scale)
        dx, dy = round(108 * self.scale), round(28 * self.scale)
        neighbor = self.image[y - dy : y + dy, u - dx : u + dx]
        if not neighbor.size or (
            (neighbor.max(axis=2) > 67).mean() > 0.12 and not self._dim_hand(u, y, dx, dy)
        ):
            return None
        if self.locate("replay", 1761, 122, radius=110, minimum=0.68):
            return None

        # Compare only gross change, never the content, player names or numerical scores.
        panel, _, _ = self.region(1240, 502, 412, 325)
        sample = cv2.resize(panel, (28, 22), interpolation=cv2.INTER_AREA)
        return Settlement(CONFIRM, ok, sample.tobytes())


def read_settlement(frame):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or frame.dtype != np.uint8:
        return None
    h, w = frame.shape[:2]
    if h < 330 or w < 640 or not 1.4 <= w / h <= 2.5:
        return None
    # Offline screenshots can include the flat Windows title bar. Live capture never does.
    offset = round(w * 23 / 1920)
    if abs(h - w * 1032 / 1920) <= 2:
        strip = frame[: offset - 1, w // 4 : 3 * w // 4 : 6]
        if strip.size and strip.std() < 2 and 95 < strip.mean() < 235:
            item = _Page(frame[offset:]).read()
            if item:
                return Settlement(
                    item.action, (item.point[0], item.point[1] + offset), item.page
                )
    return _Page(frame).read()
