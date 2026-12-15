"""Determine winds from the current frame, without a remembered dealer or round."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

WINDS = "ESWN"
# Own, right, opposite, left in a normalized crop of the central scoreboard.
CORNERS = ((54, 197), (306, 197), (296, 31), (66, 31))


@lru_cache(1)
def _references():
    with np.load(Path(__file__).with_name("wind_features.npz"), allow_pickle=False) as f:
        return f["anchor"], f["refs"].reshape(-1, 1024), f["labels"].tolist()


def _glyph(mask):
    _, refs, labels = _references()
    ink = (mask >= 96).astype(np.uint8)
    x, y, w, h = cv2.boundingRect(ink)
    if w < 14 or h < 14 or not 0.18 < ink.sum() / (w * h) < 0.8:
        return None
    q = cv2.resize(mask[y : y + h, x : x + w], (32, 32)).astype(np.float32) / 255
    q = cv2.GaussianBlur(q, (5, 5), 1.1)
    q -= q.mean()
    q /= max(1e-6, np.linalg.norm(q))
    scores = np.einsum("ij,j->i", refs, q.ravel())
    first = int(scores.argmax())
    second = max(s for s, k in zip(scores, labels) if k != labels[first])
    if scores[first] >= 0.56 and scores[first] - second > 0.105:
        return labels[first]
    return None


def _seat(board, dx, dy):
    # Each seat has the same clockwise order. The one red square is the
    # dealer, including in South rounds. Cross-check the pale wind glyphs
    # when visible. Two matching glyphs can outvote an obscured red badge.
    red, navy, votes = [], [], []
    for i, (x, y) in enumerate(CORNERS):
        x += dx
        y += dy
        chip = board[y - 13 : y + 13, x - 21 : x + 21]
        if chip.shape[:2] != (26, 42):
            continue
        b, g, r = cv2.split(chip.astype(np.int16))
        if np.mean((r > 85) & (r - g > 42) & (r - b > 30)) > 0.21:
            red.append((-i) % 4)
        elif np.mean((b - g > 16) & (b - r > 14) & (g < 78)) > 0.18:
            navy.append(i)
            mask = np.clip((g - 53) * 2.2, 0, 255).astype(np.uint8)
            letter = _glyph(cv2.resize(np.rot90(mask, -i), (64, 64)))
            if letter and letter != "E":
                votes.append((WINDS.index(letter) - i) % 4)
    if len(red) == 1 and len(navy) >= 2:
        if len(votes) >= 2 and red[0] not in votes:
            return None
        return WINDS[red[0]]
    if not red and len(votes) >= 2 and len(set(votes)) == 1:
        return WINDS[votes[0]]
    return None


def register_board(im, scale, top):
    """Map the hand geometry to the table centre. A missing wind stays unknown."""
    step = scale / 1000
    matrix = np.float32([[step, 0, im.shape[1] * 0.5 - 180 * step], [0, step, top + 232 * step]])
    board = cv2.warpAffine(im, matrix, (360, 336), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    b, g, r = cv2.split(board.astype(np.float32))
    cyan = np.clip((np.minimum(b - r, g - r) - 12) * 2.4, 0, 255).astype(np.uint8)
    # Register the independent "局" character before reading the first
    # character. This absorbs shifts due to hover, scaling and title bars.
    anchor = _references()[0]
    m = cv2.matchTemplate(cyan[72:215, 182:232], anchor, cv2.TM_CCOEFF_NORMED)
    _, value, _, (x, y) = cv2.minMaxLoc(m)
    dx, dy = 0, 48
    field = None
    if value >= 0.56:
        dx, dy = x - 11, y - 9
        field = _glyph(cyan[80 + dy : 110 + dy, 140 + dx : 171 + dx])
    seat = _seat(board, dx, dy)
    if field is None:
        return field, seat, None
    # Reuse the same registration for digits, including in a title-bar crop.
    matrix[:, 2] += np.float32([dx * step, dy * step])
    aligned = cv2.warpAffine(im, matrix, (360, 232), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR)
    return field, seat, aligned


def read_winds(im, scale, top):
    return register_board(im, scale, top)[:2]
