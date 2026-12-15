"""Locate a right-aligned four-player action menu relative to its skip button."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

SCALE = 0.46
PITCH_X = 262
PITCH_Y = 118
SLOTS = ((0, 0), (1, 0), (2, 0), (0, 1), (1, 1))


@lru_cache(1)
def patterns():
    root = Path(__file__).resolve().parent
    with np.load(root / "action_features.npz", allow_pickle=False) as z:
        names = {
            "chi": "吃",
            "pon": "碰",
            "skip": "过",
            "kan": "杠",
            "reach": "立直",
            "abort": "流局",
        }
        all_patterns = {names[k]: z[k] for k in z.files if k in names}
    with np.load(root / "win_features.npz", allow_pickle=False) as z:
        all_patterns.update({"荣和": z["hu"], "自摸": z["zimo"]})
    return all_patterns


@lru_cache(1)
def _strokes():
    """Exclude the table skin and retain the light strokes with their dark outlines."""
    strokes = {}
    for key, img in patterns().items():
        versions = []
        for z in (1, 0.96, 1.05, 0.9, 1.115):
            patch = cv2.resize(img, None, fx=z, fy=z)
            mask = cv2.dilate(
                (patch > 153).astype(np.uint8),
                cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5)),
            )
            versions.append((patch, mask))
        strokes[key] = versions
    return strokes


def _score(area, versions, center):
    best = (0.0, None)
    for patch, mask in versions:
        h, w = patch.shape
        if h > area.shape[0] or w > area.shape[1]:
            continue
        scores = cv2.matchTemplate(area, patch, cv2.TM_CCOEFF_NORMED, mask=mask)
        scores[~np.isfinite(scores) | (scores > 1.001)] = 0
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        dx = x + w / 2 - center[0]
        dy = y + h / 2 - center[1]
        if abs(dx) > 17 or abs(dy) > 17:
            continue
        if score > best[0] and np.std(area[y : y + h, x : x + w][mask > 0]) > 16:
            best = score, (dx / SCALE, dy / SCALE, h / SCALE)
    return best


def _cell(gray, x, y):
    x0, y0 = max(0, round(x - 52)), max(0, round(y - 37))
    part = gray[y0 : round(y + 37), x0 : round(x + 52)]
    return part, (x - x0, y - y0)


def _scan(gray, x, y, labels):
    part, center = _cell(gray, x, y)
    if not part.size or np.ptp(part) < 63:
        return {}
    found = {}
    for name in labels:
        value, point = _score(part, _strokes()[name], center)
        if point:
            dx, dy, h = point
            found[name] = (value, (x / SCALE + dx, y / SCALE + dy, h))
    return found


def win_ink(image, key):
    """Color classes on the whole button, so alternate brush lettering still matches."""
    b, g, r = cv2.split(image.astype(np.int16))
    if key == "荣和":
        plaque = (r > 67) & (r - g > 42) & (r - b > 48) & (abs(g - b) < 27) & (g < 130)
    else:
        plaque = (r > 74) & (r - g > 50) & (r - b > 22) & (b - g > 6) & (g < 135)
    gold = (g > 115) & (r > 190) & (r - b > 31) & (r - g > 1) & (g - b > 6)
    return np.where(plaque, 213, np.where(gold, 110, 0)).astype(np.uint8)


@lru_cache(1)
def _win_shapes():
    with np.load(Path(__file__).with_name("win_features.npz"), allow_pickle=False) as z:
        return {k: z[n] for k, n in (("荣和", "hu_ink"), ("自摸", "zimo_ink"))}


def _win_color(part, x, y):
    if x < 111 or y < 56 or x + 111 > part.shape[1] or y + 60 > part.shape[0]:
        return {}
    left, top = max(0, round(x - 151)), max(0, round(y - 84))
    patch = part[top : round(y + 87), left : round(x + 151)]
    scores = {}
    for name, proto in _win_shapes().items():
        ink = win_ink(patch, name)
        if np.mean(ink == 213) < 0.063 or np.mean(ink == 110) < 0.016:
            continue
        # The red ron plaque has yellow ink. Tsumo is rose-colored with
        # pale lettering. Neither the amber reach plaque nor a red table
        # skin alone is sufficient to identify a win.
        b, g, r = cv2.split(
            part[round(y) - 56 : round(y) + 60, round(x) - 111 : round(x) + 111].astype(np.int16)
        )
        base = (r > 70) & (r - g > 42) & (r - b > 48) & (g < 112)
        bright = (g > 119) & (r > 208) & (r - b > 32) & (g - b > 21)
        if name == "荣和":
            if np.mean(base & (abs(b - g) < 19)) < 0.22 or np.mean(bright & (g - b > 49)) < 0.035:
                continue
        elif np.mean(base & (b - g >= 19)) < 0.08 or np.mean(bright) < 0.021:
            continue
        area = cv2.resize(ink, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
        for z in (1, 0.94, 1.08):
            pattern = cv2.resize(proto, None, fx=z, fy=z)
            h, w = pattern.shape
            if h > area.shape[0] or w > area.shape[1]:
                continue
            _, v, _, (u, t) = cv2.minMaxLoc(cv2.matchTemplate(area, pattern, cv2.TM_CCOEFF_NORMED))
            cx, cy = left + (u + w / 2) / SCALE, top + (t + h / 2) / SCALE
            if abs(cx - x) > 32 or abs(cy - y) > 31:
                continue
            marked = area[t : t + h, u : u + w]
            overlap = cv2.matchTemplate(
                (marked > 157).astype(np.uint8),
                (pattern > 157).astype(np.uint8),
                cv2.TM_CCORR_NORMED,
            )[0, 0]
            if v > scores.get(name, (0,))[0]:
                scores[name] = (v, float(overlap), (cx, cy, 84 * z))
    return scores


def _occupied(part, x, y):
    """Flag an unreadable colored plaque. A straight table seam alone is insufficient."""
    x, y = round(x), round(y)
    center = part[y - 27 : y + 27, x - 64 : x + 64]
    stripe = part[y + 35 : y + 54, x - 80 : x + 80]
    if stripe.shape[:2] != (19, 160) or not center.size:
        return False
    spread = np.ptp(center, axis=2)
    if np.mean(spread > 48) < 0.16 or np.std(cv2.cvtColor(center, cv2.COLOR_BGR2GRAY)) < 24:
        return False
    diff = cv2.absdiff(stripe[4:], stripe[:-4]).max(axis=2)
    return bool(np.max((diff > 25).mean(axis=1)) > 0.69)


def read_menu(part, gray):
    """Anchor the two rows to a positively matched bottom-right skip glyph.

    Each predicted cell is only a search region. Its label and position
    must be measured independently. Return None for nonstandard layouts
    so the caller can check for free-standing buttons and OCR evidence.
    """
    small = cv2.resize(gray, None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_AREA)
    anchor = _scan(small, 866 * SCALE, (gray.shape[0] - 97) * SCALE, ["过"]).get("过")
    if not anchor or anchor[0] < 0.80:
        # The compact OCR fallback omits the upper part of the second row.
        # A missing or shadowed skip button must not silently remove a choice.
        top = gray.shape[0] - 97 - PITCH_Y
        for x in (866, 866 - PITCH_X):
            if _occupied(part, x, top) or any(
                v >= 0.63 for v, _ in _scan(small, x * SCALE, top * SCALE, patterns()).values()
            ):
                return {}, frozenset(), True
        return None
    x, y, _ = anchor[1]
    found = {"过": anchor[1]}
    verified = {"过"}
    uncertain = False
    candidates = [k for k in patterns() if k != "过"]
    gap = False
    for col, row in SLOTS[1:]:
        cx, cy = x - col * PITCH_X, y - row * PITCH_Y
        matches = _scan(small, cx * SCALE, cy * SCALE, candidates)
        # The color test is independent of the particular win character.
        # Do not turn conflicting evidence into a confirmed press.
        wins = _win_color(part, cx, cy)
        reliable = {
            k: box for k, (v, overlap, box) in wins.items() if v >= 0.55 and overlap >= 0.65
        }
        if reliable:
            key, box = next(iter(reliable.items()))
            if len(reliable) > 1 or any(v >= 0.65 for k, (v, _) in matches.items() if k != key):
                uncertain = True
                continue
            if matches.get(key, (0,))[0] >= 0.78:
                box = matches[key][1]
            confirmed = True
        else:
            if any(v >= 0.46 and overlap >= 0.55 for v, overlap, _ in wins.values()):
                uncertain = True
            ranked = sorted(matches.items(), key=lambda item: item[1][0], reverse=True)
            if not ranked or ranked[0][1][0] < 0.65:
                if _occupied(part, cx, cy) or (ranked and ranked[0][1][0] >= 0.57):
                    uncertain = True
                gap = True
                continue
            key, (score, box) = ranked[0]
            confirmed = score >= 0.78 and (len(ranked) == 1 or score - ranked[1][1][0] >= 0.09)
        if key in found:
            uncertain = True
            continue
        found[key] = box
        uncertain |= gap
        if confirmed:
            verified.add(key)
        else:
            uncertain = True
    # Keep row-major screen order for the existing JSON Lines adapters.
    return dict(reversed(found.items())), frozenset(verified), uncertain
