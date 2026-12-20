"""Four-player score, wall and counter recognition from two independent regions."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .winds import register_board

# Rectangles in the registered 360 x 232 scoreboard. Read each player upright.
# x, y, right, bottom, centre of text in the rotated patch, character pitch.
POINT_AREAS = (
    (121, 151, 240, 180, 58.6, 14.9),
    (244, 67, 277, 154, 46.0, 10.05),
    (130, 46, 230, 73, 51.9, 14.0),
    (83, 67, 118, 154, 45.0, 10.1),
)
FEATURES = Path(__file__).with_name("number_features.npz")


def masks(board):
    b, g, r = cv2.split(board.astype(np.int16))
    # Ignore the turn light that runs just outside each score.
    gold = np.clip((np.minimum(r - b, g - b + 48) - 26) * 2, 0, 255).astype(np.uint8)
    cyan = np.clip((np.minimum(b - r, g - r) - 12) * 2.4, 0, 255).astype(np.uint8)
    return gold, cyan


def score_cells(gold, seat):
    x, y, right, bottom, mid, pitch = POINT_AREAS[seat]
    strip = np.ascontiguousarray(np.rot90(gold[y:bottom, x:right], -seat))
    lo, _, width, height = cv2.boundingRect((strip > 95).astype(np.uint8))
    count = round((width + 1.6) / pitch)
    if not 1 <= count <= 6 or height < strip.shape[0] * 0.43:
        return []
    offset = lo + width / 2 - mid
    if abs(offset) > 0.34 * pitch:
        return []
    # A leading 1 is narrower than a zero. Do not shift the rest of the row.
    start = mid + np.clip(offset, -1.1, 1.1) - count * pitch / 2
    edges = [round(start + i * pitch) for i in range(count + 1)]
    if edges[0] < 0 or edges[-1] > strip.shape[1]:
        return []
    return [strip[:, a:b] for a, b in zip(edges, edges[1:])]


def centre_cells(cyan):
    return cyan[79:111, 170:192], (cyan[117:144, 171:193], cyan[117:144, 194:217])


def counter_strip(im, scale=None, top=0):
    """Scale the upper-left panel, or locate both stick bodies in a cropped example."""
    if scale is not None:
        step = scale / 1000
        mat = np.float32([[step, 0, 0], [0, step, top + 115 * step]])
        im = cv2.warpAffine(im, mat, (306, 56), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    h, w = im.shape[:2]
    if w < 110 or h < 20:
        return None
    white = cv2.inRange(im, (143, 143, 143), (255, 255, 255))
    # At small widths the black pips can break the second stick into
    # disconnected fragments. Close the body only for finding the anchors.
    white = cv2.morphologyEx(
        white, cv2.MORPH_CLOSE, np.ones((round(0.006 * w) * 2 + 1, 1), np.uint8)
    )
    rects = cv2.connectedComponentsWithStats(white)[2][1:]
    poles = [
        (x + a / 2, y + b / 2, b)
        for x, y, a, b, area in rects
        if 0.025 * w < a < 0.055 * w and 2.35 < b / a < 3.85 and area > 0.68 * a * b
    ]
    for x, y, height in poles:
        for x2, y2, h2 in poles:
            step = (x2 - x) / 127
            if not (
                0.34 * w < x2 - x < 0.47 * w
                and abs(y2 - y) < 3 * step
                and abs(h2 - height) < 4 * step
                and 27 < height / step < 38
            ):
                continue
            mat = np.float32([[step, 0, x - 9 * step], [0, step, (y + y2) / 2 - 19 * step]])
            strip = cv2.warpAffine(
                im, mat, (249, 40), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR
            )
            red = strip[13:25, 4:15].astype(np.int16)
            if np.count_nonzero(red[:, :, 2] - red[:, :, 1] > 55) < 8:
                continue
            gray = strip.min(axis=2)
            if np.count_nonzero(gray[6:32, 132:140] < 135) < 12:
                continue
            return np.clip((gray.astype(np.int16) - 60) * 1.5, 0, 255).astype(np.uint8)
    return None


def counter_cells(strip, i):
    if strip is None:
        return []
    shift = 127 * i
    cross = strip[14:32, 32 + shift : 49 + shift]
    if not 0.19 <= (cross > 115).mean() <= 0.76:
        return []
    patch = strip[:, 51 + shift : 106 + shift]
    x, _, w, h = cv2.boundingRect((patch > 115).astype(np.uint8))
    if not (21 <= h <= 35 and 8 <= w < 50 and 1 <= x <= 16):
        return []
    if w <= 23:
        return [patch]
    if w < 29:
        return []
    split = 23 + int(np.argmin(patch[:, 23:30].sum(axis=0)))
    return [patch[:, :split], patch[:, split:]]


def glyph(mask):
    """Centre on printed ink without stretching 1 to the width of 0."""
    high = int(mask.max()) if mask.size else 0
    if high < 101:
        return None
    ink = (mask >= max(54, round(0.42 * high))).astype(np.uint8)
    x, y, w, h = cv2.boundingRect(ink)
    if h < 9 or w < 3 or not 0.13 < ink.sum() / (w * h) < 0.92:
        return None
    ink_image = cv2.resize(mask[y : y + h, x : x + w], (16, 24), interpolation=cv2.INTER_LINEAR)
    return cv2.GaussianBlur(ink_image, (3, 3), 0.75)


@lru_cache(1)
def references():
    with np.load(FEATURES, allow_pickle=False) as src:
        out = {}
        for name in ("score", "wall", "number", "stick"):
            samples = src[name].reshape(-1, 16 * 24).astype(np.float32)
            samples -= samples.mean(axis=1, keepdims=True)
            samples /= np.maximum(1e-6, np.linalg.norm(samples, axis=1, keepdims=True))
            out[name] = samples, src[name + "_labels"]
        return out


def candidates(mask, group):
    q = glyph(mask)
    if q is None:
        return []
    q = q.astype(np.float32).ravel()
    q -= q.mean()
    q /= max(1e-6, np.linalg.norm(q))
    refs, labels = references()[group]
    scores = np.full(10, -1, np.float32)
    np.maximum.at(scores, labels, np.einsum("ij,j->i", refs, q))
    return [(int(n), float(scores[n])) for n in scores.argsort()[:-3:-1]]


def number(cells, group):
    if not cells:
        return None
    value = 0
    for cell in cells:
        ranks = candidates(cell, group)
        if group == "score" and cell.size and (not ranks or ranks[0][1] < 0.63):
            # A stroke of the adjacent digit (notably 4 in 21400) can
            # bleed into a narrow 1. Only trim an isolated edge column,
            # separated by at least two clear pixels from the main glyph.
            ink = cell > max(54, round(0.42 * int(cell.max())))
            for edge in (ink, ink[:, ::-1]):
                if 0 < edge[:, 0].sum() <= 4 and not edge[:, 1:3].any():
                    trimmed = cell[:, 1:] if edge is ink else cell[:, :-1]
                    retry = candidates(trimmed, group)
                    if retry and retry[0][1] > 0.88 and retry[0][1] - retry[1][1] > 0.10:
                        ranks = retry
                    break
        if not ranks:
            return None
        (best, quality), (_, other) = ranks
        if quality < (0.63 if group == "score" else 0.68) or quality - other < 0.025:
            return None
        value = 10 * value + best
    return value


def read_counters(im, scale=None, top=0):
    """Return (riichi sticks, honba). A missing or illegible digit stays unknown."""
    strip = counter_strip(im, scale, top)
    return tuple(number(counter_cells(strip, i), "stick") for i in range(2))


def read_scoreboard(im, scale, top):
    field, seat, board = register_board(im, scale, top)
    hand_number, remaining, points = None, None, None
    if board is not None:
        gold, cyan = masks(board)
        index, wall = centre_cells(cyan)
        hand_number = number([index], "number")
        remaining = number(wall, "wall")
        if remaining is not None and remaining > 70:
            remaining = None
        scores = tuple(number(score_cells(gold, i), "score") for i in range(4))
        if (
            all(n is not None and 0 <= n <= 100000 and n % 100 == 0 for n in scores)
            and sum(scores) <= 100000
            and sum(scores) % 1000 == 0
        ):
            points = scores
    return field, seat, hand_number, remaining, points


def room_mask(im, scale, top):
    step = scale / 1000
    mat = np.float32([[step, 0, 0], [0, step, top + 170 * step]])
    strip = cv2.warpAffine(im, mat, (320, 49), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    b, g, r = cv2.split(strip.astype(np.int16))
    return np.clip((np.minimum(g - b, r - b) - 25) * 5, 0, 255).astype(np.uint8)


@lru_cache(1)
def _east_label():
    with np.load(FEATURES, allow_pickle=False) as f:
        return f["east"]


def east_room(im, scale, top):
    # Recognize the whole 四人东 suffix. Absence is not evidence of a hanchan.
    text = room_mask(im, scale, top)
    result = cv2.matchTemplate(text[:, 119:], _east_label(), cv2.TM_CCOEFF_NORMED)
    return True if result.max() > 0.78 else None


def read_table_info(im, scale, top):
    field, seat, index, wall, points = read_scoreboard(im, scale, top)
    sticks, honba = read_counters(im, scale, top)
    # Do not account for honba as money on the table. During a riichi payment
    # the score and stick animations may finish on different frames.
    if points is not None:
        gap = 100000 - sum(points)
        if gap < 0 or gap % 1000 or (sticks is not None and gap != sticks * 1000):
            points = None
    return dict(
        round=field,
        seat=seat,
        handNumber=index,
        remaining=wall,
        points=points,
        riichiSticks=sticks,
        honba=honba,
        eastOnly=east_room(im, scale, top),
    )
