"""Verify the still-visible strokes of a tile under the diagonal dora glint."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

SIZE = 28


def _ink(tile):
    _, green, red = cv2.split(
        cv2.resize(tile, (SIZE, SIZE), interpolation=cv2.INTER_AREA).astype(np.float32)
    )
    return (
        np.stack(
            (np.clip(210 - np.minimum(green, red), 0, 165), np.clip(red - green, -100, 150)),
            axis=-1,
        )
        / 155
    )


@lru_cache(maxsize=36)
def _variants(code):
    # Preserve the relative positions of strokes. Warping the remaining
    # printed bounding box would turn a partially washed 三 into 二.
    path = Path(__file__).parent / "templates" / (code + ".png")
    face = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)[
        16:125, 3:77
    ].copy()
    face[:19, 57:] = 222
    ink = _ink(cv2.resize(face, (74, 74), interpolation=cv2.INTER_AREA))
    buf = np.pad(ink, ((2, 2), (2, 2), (0, 0)))
    refs = np.stack([buf[y : y + SIZE, x : x + SIZE] for y in range(5) for x in range(5)])
    return refs, refs**2


def _similarity(ink, refs, squares, mask):
    dot = np.einsum("ihwc,hwc->i", refs, ink * mask[:, :, None])
    norms = np.einsum("ihwc,hw->i", squares, mask)
    return dot / np.sqrt(np.maximum(1e-6, norms * np.sum(ink**2 * mask[:, :, None])))


def lit_bonus(face, bonus, *, river=False):
    """A moving light stripe plus matching ink is evidence. A dora label alone is not."""
    if not bonus or face.max() < 239:
        return None
    bright = cv2.resize(face, (SIZE, SIZE)).min(2) > 236
    if not 0.012 < bright.mean() < 0.39:
        return None
    y, x = np.indices(bright.shape)
    diag = x + 0.715 * y
    lo, hi = np.percentile(diag[bright], (1, 99))
    if not 0.075 * SIZE < hi - lo < 0.54 * SIZE:
        return None
    # Downweight the washed band. Keep both sides and the ink's color.
    mask = np.where((diag >= lo - 1) & (diag <= hi + 1), 0.32, 1.0).astype(np.float32)
    mask[:2] = mask[-2:] = mask[:, :2] = mask[:, -2:] = 0
    ink = _ink(face)
    ink[bright] = 0
    digit = mask.copy()
    digit[SIZE // 2 - 1 :] = 0
    hits = []
    for code in bonus:
        if code == "5z":
            continue
        refs, squares = _variants(code)
        full = _similarity(ink, refs, squares, mask)
        upper = _similarity(ink, refs, squares, digit)
        j = np.argmax(full + upper)
        if code.endswith("m") and upper[j] < (0.56 if river else 0.65):
            continue
        if full[j] < (0.77 if river else 0.85) and not (
            river and code == "7z" and min(full[j], upper[j]) >= 0.60
        ):
            continue
        hits.append((code, round(float(full[j]), 3)))
    if len(hits) == 1:
        return hits[0]
    return None
