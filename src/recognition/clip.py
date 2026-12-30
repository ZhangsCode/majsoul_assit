"""Recover glint-covered ink from a clearer instant of the same client view."""

import cv2
import numpy as np


def _still(current, prior, scale, top, *, exposed=False):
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
    # The turn light and the pointer can pulse while a public tile stays
    # fixed. A separate per-face test is still required at the current slot.
    scoreboard = (
        (-0.048, 0.048, 0.344, 0.424, 0.003) if exposed else (-0.12, 0.12, 0.288, 0.492, 0.003)
    )
    for left, right, y0, y1, limit in (
        scoreboard,
        (-0.56, 0.47, 0.56, 0.75, 0.012 if exposed else 0.007),  # response and selection panels
        (-0.69, 0.60, 0.866, 0.98, 0.048),  # hand
        (-0.44, 0.44, 0.10, 0.738, 0.020 if exposed else 0.013),  # rivers and turn marker
    ):
        x = slice(
            max(0, round(width / 2 + left * scale)), round(width / 2 + right * scale), step
        )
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


def _same_face(now, clear, *, upright=None, corner=False):
    """Only a narrow, additive, diagonal band may differ within this tile."""
    h, w = now.shape[:2]
    if _bright(clear) > 0.009 * h * w:
        return False
    diff = cv2.subtract(now, clear)
    if np.mean(cv2.subtract(clear, now).max(2) > 17) > 0.004:
        return False
    changed = diff.max(2) > 18
    if corner:
        # Round to whole pixels on distant faces (sometimes only 19×13).
        if not 0.004 * h * w < changed.sum() <= np.ceil(0.045 * h * w):
            return False
        if not np.any(now[changed].min(1) >= 233):
            return False
        yy, xx = np.where(changed)
        if not (
            (yy.max() < round(0.42 * h) or yy.min() >= round(0.58 * h))
            and (xx.max() < round(0.42 * w) or xx.min() >= round(0.58 * w))
        ):
            return False
    elif not 0.014 < changed.mean() < 0.49:
        return False
    else:
        yy, xx = np.where(changed)
    # Opposite tiles use a descending stripe, sideways tiles an ascending one.
    if upright is None:
        upright = h > 0.63 * w
    slope = 0.72 if upright else -1.45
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


def exposed_source(current, history, cut, scale, top, *, upright):
    """Use a real lower-glare frame for this face only, never for its location."""
    if not history:
        return current
    now = _region(current, cut)
    area = cut[2] * cut[3]
    if _bright(now) < 0.04 * area:
        return current
    for prior in history:
        if prior.shape != current.shape or prior.dtype != current.dtype:
            break
        if not _still(current, prior, scale, top, exposed=True):
            break
        old = _region(prior, cut)
        # A small reflection entering the old corner is allowed only under
        # the two independent stripe checks below.
        if _bright(old) >= 0.045 * area:
            continue
        if _same_face(now, old, upright=upright):
            return prior
        # A glint may just be entering one corner in the earlier frame.
        # Verify both changes against the shared ink. Never match a composite.
        lower = cv2.min(now, old)
        if _same_face(now, lower, upright=upright) and _same_face(
            old, lower, upright=upright, corner=True
        ):
            return prior
        # A different face at the same slot invalidates anything older.
        if np.mean(cv2.absdiff(now, old).max(2) > 18) > 0.045:
            break
    return current


def _pointer(now, prior):
    """The pulsing lime pointer can bleach the centre pip on the previous discard."""
    h, w = now.shape[:2]
    diff = cv2.subtract(now, prior).max(2)
    changed = diff > 18
    if (
        not 0.025 < changed.mean() < 0.28
        or np.mean(cv2.subtract(prior, now).max(2) > 12) > 0.002
    ):
        return False
    x, y, a, b = cv2.boundingRect(changed.astype(np.uint8))
    if not (0.18 * w < a < 0.68 * w and 0.14 * h < b < 0.72 * h and x > 0 and x + a < w):
        return False
    if np.mean(prior.min(2)[~changed] < 130) <= 0.06:
        return False
    blue, green, red = now.astype(np.int16).transpose(2, 0, 1)
    if (
        np.mean((green[changed] > 235) & (red[changed] > 105)) > 0.69
        and np.mean(((green - blue > 24) & (green > 220))[changed]) > 0.21
        and np.mean(diff[~changed] > 6) < 0.018
    ):
        return True
    # Downsampling blends the white centre into the dark pips. Require
    # a tapering lime triangle and unchanged ink outside its 1px fringe.
    lime = (green > 218) & (green - blue > 30) & (green > red) & (red > 100)
    triangle = (lime & changed)[y : y + b, x : x + a]
    if b < 5 or not 1.3 < a / b < 2.6:
        return False
    base, middle, tip = (band.mean() for band in np.array_split(triangle, 3))
    if not (base > 0.52 and base > middle > tip and tip < 0.30):
        return False
    outside = cv2.dilate(changed.astype(np.uint8), None) == 0
    return bool(outside.mean() > 0.49 and np.mean(diff[outside] > 6) < 0.004)


def _pointer_source(now, clear):
    """Tiny disconnected white specks occur around the printed circles on 8p."""
    if not _pointer(now, clear):
        return False
    white = cv2.inRange(clear, (237,) * 3, (255,) * 3)
    if cv2.countNonZero(white) > 0.025 * white.size:
        return False
    # A contiguous stripe or a second arrow is not a clean reference.
    blue, green, red = clear.astype(np.int16).transpose(2, 0, 1)
    if np.mean((green > 215) & (green - blue > 28) & (green > red)) > 0.008:
        return False
    regions = cv2.connectedComponentsWithStats(white, connectivity=8)[2][1:]
    return not len(regions) or regions[:, cv2.CC_STAT_AREA].max() <= max(3, 0.004 * white.size)


def clear_river_marks(im, history, boxes, scale, top):
    """Keep current geometry. Only restore an additive effect on the same printed face.

    A flashing turn light on the scoreboard can block the full-table clip. For a
    river cell, require a stable inner scoreboard and unchanged surrounding ink.
    The original frame still provides the halo, motion and all click evidence.
    """
    if not history:
        return im
    lit = []
    center = im.shape[1] / 2
    for x, y, w, h in boxes:
        u, v = abs(x + w / 2 - center) / scale, (y - top) / scale
        if 0.17 < u < 0.45 and 0.248 < v < 0.49 and 0.061 < w / scale < 0.088:
            # Sideways paper is wider than tall. Its bevel reverses the aspect
            # test on the last tile, so crop at the projected ink height first.
            height = min(h, round((0.032 + 0.034 * (v + 0.02 - 0.28)) * scale))
            cell = (x, y, w, height)
            face = _region(im, cell)
            if (
                _bright(face) > 0.012 * w * height
                or cv2.countNonZero(cv2.inRange(face, (0, 219, 101), (215, 255, 255)))
                > 0.025 * w * height
            ):
                lit.append(cell)
    if not lit:
        return im
    anchor = (
        slice(max(0, round(top + 0.344 * scale)), round(top + 0.424 * scale), 2),
        slice(round(center - 0.048 * scale), round(center + 0.048 * scale), 2),
    )
    output = im
    for prior in history:
        if prior.shape != im.shape or prior.dtype != im.dtype:
            break
        if np.mean(cv2.absdiff(prior[anchor], im[anchor]).max(2) > 35) > 0.004:
            break
        for box in lit.copy():
            now, clear = _region(im, box), _region(prior, box)
            if not (_pointer_source(now, clear) or _same_face(now, clear)):
                continue
            if output is im:
                output = im.copy()
            _region(output, box)[:] = clear
            lit.remove(box)
        if not lit:
            break
    return output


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
