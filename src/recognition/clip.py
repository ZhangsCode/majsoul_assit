"""Recover glint-covered ink from a clearer instant of the same client view."""

import cv2
import numpy as np


def _still(current, prior, scale, top):
    # Work on the small, stable parts of the table only. Ignore the assistant's
    # banner, player animations and clock. A boundary cuts off all older frames.
    width = current.shape[1]
    y0 = max(0, round(top + 0.008 * scale))
    y1 = max(0, round(top + 0.15 * scale))
    indicators = (slice(y0, y1, 2), slice(0, round(0.30 * scale), 2))
    if y1 > y0:
        delta = cv2.absdiff(current[indicators], prior[indicators])
        if (
            delta.size
            and cv2.countNonZero(cv2.inRange(delta, (0, 0, 0), (55, 55, 55)))
            < 0.995 * delta.shape[0] * delta.shape[1]
        ):
            return False
    step = max(1, round(scale / 300))
    for left, right, y0, y1, limit in (
        (-0.12, 0.12, 0.288, 0.492, 0.003),  # scoreboard
        (-0.56, 0.47, 0.56, 0.75, 0.007),  # response and selection panels
        (-0.69, 0.60, 0.866, 0.98, 0.048),  # hand
        (-0.44, 0.44, 0.10, 0.738, 0.013),  # rivers and turn marker
    ):
        x = slice(max(0, round(width / 2 + left * scale)), round(width / 2 + right * scale), step)
        y = slice(max(0, round(top + y0 * scale)), round(top + y1 * scale), step)
        a, b = current[y, x], prior[y, x]
        if not a.size:
            return False
        diff = cv2.absdiff(a, b)
        same = cv2.inRange(diff, (0, 0, 0), (67, 67, 67))
        if cv2.countNonZero(same) < (1 - limit) * same.size:
            return False
    return True


def _region(im, box):
    x, y, w, h = box
    return im[y : y + h, x : x + w]


def _bright(image):
    return cv2.countNonZero(cv2.inRange(image, (237, 237, 237), (255, 255, 255)))


def _same_face(now, clear):
    """Only a narrow, additive, diagonal band may differ within this tile."""
    h, w = now.shape[:2]
    if _bright(clear) > 0.009 * h * w:
        return False
    diff = cv2.subtract(now, clear)
    if np.mean(cv2.subtract(clear, now).max(2) > 17) > 0.004:
        return False
    changed = diff.max(2) > 18
    if not 0.014 < changed.mean() < 0.49:
        return False
    yy, xx = np.where(changed)
    # Opposite tiles use a descending stripe, sideways tiles an ascending one.
    slope = 0.72 if h > 0.63 * w else -1.45
    along = xx / w + slope * yy / h
    lo, hi = np.percentile(along, (0.5, 99.5))
    if hi - lo > (0.67 if slope > 0 else 0.97):
        return False
    shared = ~changed
    dark = clear.min(2) < 135
    if not dark.any() or np.count_nonzero(shared & dark) < 0.16 * np.count_nonzero(dark):
        return False
    # Suppress dimmed states and hover tints. A clipped glint can change
    # channels by different amounts only where one of them is near white.
    delta = diff[changed].astype(np.int16)
    visible = now[changed] < 247
    spread = np.where(visible, delta, 0).max(1) - np.where(visible, delta, 255).min(1)
    return bool(np.mean(spread > 26) < 0.14)


def clear_glints(current, history, boxes, hand, scale, top):
    """Use one common low-glare instant for verified tiles. Retain all live geometry."""
    if not history:
        return current
    cells = set(tuple(b) for b in hand)
    for x, y, w, h in boxes:
        if (
            0.019 * scale < w < 0.105 * scale
            and 0.016 * scale < h < 0.091 * scale
            and y > top + 0.085 * scale
        ):
            cells.add((x, y, w, h))
    lit = [b for b in sorted(cells) if _bright(_region(current, b)) > 0.012 * b[2] * b[3]]
    if not lit:
        return current

    def amount(image):
        return sum(_bright(_region(image, b)) / (b[2] * b[3]) for b in lit)

    best = None
    score = amount(current)
    for prior in history:
        if (
            prior.shape != current.shape
            or prior.dtype != current.dtype
            or not _still(current, prior, scale, top)
        ):
            break
        value = amount(prior)
        if value < score:
            best, score = prior, value
            if value == 0:
                break
    if best is None:
        return current
    output = current
    for box in lit:
        patch = _region(best, box)
        if not _same_face(_region(current, box), patch):
            continue
        if output is current:
            output = current.copy()
        _region(output, box)[:] = patch
    return output
