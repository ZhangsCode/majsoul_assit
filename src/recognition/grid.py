"""Position-aware recovery for visible tile faces on a four-player table.

A cell proposes where to look. Only pixels can establish an occupied cell.
All measurements use this frame's hand scale, never a desktop resolution.
"""

from statistics import median

import cv2
import numpy as np

from .tiles import _match, _orient


def reflected_face(face):
    """Recover printed ink under the moving diagonal highlight on dora.

    Estimate the band on the normalized face. Pixels outside the band keep
    their original colors. Pure white pixels contain no recoverable detail.
    Require a strong template result and agreement across two exposure gains.
    """
    h, w = face.shape[:2]
    bright = face.min(axis=2) > 239
    if not 0.012 < bright.mean() < 0.42:
        return None
    y, x = np.indices((h, w))
    axis = x + (0.69 * w / h) * y
    lo, hi = np.percentile(axis[bright], (1, 99))
    if not 0.09 * w < hi - lo < 0.53 * w:
        return None
    band = np.maximum(0, 1 - abs(axis - (lo + hi) / 2) / (0.71 * (hi - lo)))
    gray = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY).astype(np.float32)
    fade = band * np.clip((255 - gray) / 35, 0, 1)
    reads = []
    for gain in (85, 110):
        corrected = np.clip(face - gain * fade[:, :, None], 0, 223).astype(np.uint8)
        # The top bevel is darker than the paper and has no printed ink.
        corrected[: round(0.08 * h)] = 222
        reads.append(_match(corrected))
    (a, q), (b, s) = reads
    if a == b and a != "5z" and min(q, s) >= 0.75 and max(q, s) >= 0.81:
        return a, min(q, s)
    return None


def red_glint(face):
    """Recover a red five from chroma when diagonal white light washes out the ink."""
    b, g, r = cv2.split(face.astype(np.int16))
    red = r - np.maximum(g, b)
    if np.mean(red > 35) < 0.095 or np.mean(np.minimum(np.minimum(b, g), r) > 238) < 0.006:
        return None
    stain = np.maximum(0, red - 9)
    flat = np.full_like(face, 220)
    flat[:, :, :2] = np.clip(220 - stain[:, :, None] * 2.4, 0, 220)
    flat[:, :, 2] = np.clip(220 - stain * 0.8, 0, 220)
    code, score = _match(flat)
    if code in ("0p", "0m", "0s") and score >= 0.78:
        return code, score
    return None


def fit_hand_cells(im, band):
    """Snap a shrunken, glint-split detection to its neighbors only on a strong match."""
    if len(band) < 4:
        return band
    width = round(median(b[2] for b in band))
    height = round(median(b[3] for b in band))
    y = round(median(b[1] for b in band))
    pitch = median([b[0] - a[0] for a, b in zip(band, band[1:])])
    out = []
    for i, box in enumerate(band):
        x, by, w, h = box
        if w < 0.93 * width and abs(by - y) < 0.15 * height:
            anchor = band[i - 1][0] + pitch if i else band[i + 1][0] - pitch
            if abs(anchor - x) < 0.28 * width:
                fitted = (round(anchor), y, width, height)
                if red_glint(_orient(im, fitted)):
                    box = fitted
        out.append(box)
    return out


def _recover_face(im, x, y, w, h):
    """Require real paper along all four sides. A covered gap is not a white dragon."""
    if x < 1 or y < 1 or x + w >= im.shape[1] or y + h > im.shape[0]:
        return False
    face = im[y : y + h, x : x + w]
    b, g, r = cv2.split(face)
    lo = cv2.min(b, cv2.min(g, r))
    hi = cv2.max(b, cv2.max(g, r))
    paper = (lo >= 156) & (hi - lo < 67)
    u, v = max(2, round(0.11 * w)), max(2, round(0.09 * h))
    if (
        paper.mean() < 0.42
        or min(paper[:v].mean(), paper[-v:].mean(), paper[:, :u].mean(), paper[:, -u:].mean())
        < 0.50
    ):
        return False
    # A pure white area with no visible boundary isn't evidence of an extra tile.
    label, score = _match(_orient(im, (x, y, w, h)))
    if label == "5z":
        side = im[y + v : y + h - v, [x - 1, x + w], :].mean(axis=2)
        if np.mean(side < 178, axis=0).min() < 0.32:
            return False
    return score >= 0.76


def hand_grid(im, candidates, scale):
    """Restore interior omissions from the measured pitch of the remaining hand."""
    if len(candidates) < 3:
        return candidates
    center = im.shape[1] / 2
    origin = center - 0.682 * scale
    base = max(y + h for x, y, w, h in candidates)
    row = [c for c in candidates if abs(c[1] + c[3] - base) < 0.065 * scale]
    gaps = [
        b[0] - a[0] for a, b in zip(row, row[1:]) if 0.079 * scale < b[0] - a[0] < 0.096 * scale
    ]
    if len(gaps) < 2 or not row or abs(row[0][0] - origin) > 0.11 * scale:
        return candidates
    pitch = median(gaps)
    if abs(row[0][0] - origin) < 0.02 * scale:
        origin = row[0][0]
    # Only fill between two observed anchors or immediately before the first.
    # The draw is separated by a wider space. Never guess a missing end tile.
    slots = {}
    for x, y, w, h in row:
        col = round((x - origin) / pitch)
        if 0 <= col < 14 and abs(x - origin - col * pitch) < 0.40 * pitch:
            slots[col] = x
    if not slots or len(slots) < 3 or max(slots) + 1 == len(slots):
        return candidates
    width = round(median(c[2] for c in row))
    height = round(median(c[3] for c in row))
    baseline = round(median(c[1] for c in row))
    found = []
    for i in range(max(slots)):
        if i in slots:
            continue
        x = round(origin + i * pitch)
        if i - 1 in slots:
            x = round(slots[i - 1] + pitch)
        if i + 1 in slots and abs(slots[i + 1] - x - pitch) < 0.12 * pitch:
            x = round((x + slots[i + 1] - pitch) / 2)
        if any(abs(x - c[0]) < 0.65 * pitch for c in candidates):
            continue
        for y in (baseline, baseline - round(0.045 * scale)):
            if _recover_face(im, x, y, width, height):
                found.append((x, y, width, height))
                break
    return sorted(candidates + found)


def side_lane(u, v):
    """The table edge fans out towards the player. Exclude avatars and the wall."""
    if u > 0:
        return 0.02 < v < 0.55 and abs(u - (0.519 + 0.325 * v)) < 0.078
    return 0.31 < v < 0.95 and abs(-u - (0.510 + 0.317 * v)) < 0.092


def _nested(small, big):
    x, y, w, h = small
    a, b, c, d = big
    return a <= x + w / 2 < a + c and b <= y + h / 2 < b + d


def _same_side_face(a, b):
    """Two masks of one face share the top edge, even if one loses the bevel."""
    x, y, w, h = a
    X, Y, W, H = b
    return (
        min(w, W) >= 0.68 * max(w, W)
        and abs(x + w / 2 - X - W / 2) < 0.25 * min(w, W)
        and abs(y - Y) < 0.35 * min(h, H)
    )


def side_cells(im, boxes, scale, top):
    """Split merged melds at the darker seams, including sideways kakan pairs."""
    center = im.shape[1] / 2
    added, replaced = [], set()
    for sign in (-1, 1):
        x0, x1 = sorted(round(center + sign * a * scale) for a in (0.43, 0.90))
        y0, y1 = (0.29, 0.96) if sign < 0 else (0.01, 0.56)
        x0, y0 = max(0, x0), max(0, round(top + y0 * scale))
        roi = im[y0 : round(top + y1 * scale), x0:x1]
        if not roi.size:
            continue
        mask = cv2.inRange(roi, (185, 185, 185), (255, 255, 255))
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
        possible = []
        for a, b, w, h, area in stats[1:]:
            # Quantize once. At 720px a narrow, ink-heavy red five can
            # have exactly 54 white pixels between two genuine seams.
            if area < int(0.00038 * scale**2):
                continue
            x, y, w, h = x0 + int(a), y0 + int(b), int(w), int(h)
            u, v = (x + w / 2 - center) / scale, (y + h / 2 - top) / scale
            if not side_lane(u, v):
                continue
            if not 0.040 < w / scale < 0.113 or not 0.016 < h / scale < 0.091:
                continue
            possible.append((x, y, w, h))
        for old in boxes:
            # A moving arm can surround an entire meld without touching it.
            # Even two stacked faces plus the lane's skew fit in this width.
            if not x0 < old[0] < x1 or not 0.04 * scale <= old[2] <= 0.24 * scale:
                continue
            contained = [p for p in possible if _nested(p, old)]
            if len(contained) < 2:
                continue
            # A single tile split by its printed figure has no full tile pitch.
            if not any(
                abs(a[0] - b[0]) > 0.75 * min(a[2], b[2])
                or abs(a[1] - b[1]) > 0.80 * min(a[3], b[3])
                for a in contained
                for b in contained
            ):
                continue
            replaced.add(old)
            added.extend(contained)
    if not replaced:
        return boxes
    kept = [b for b in boxes if b not in replaced]
    # A bounding rectangle can enclose other connected components. Never
    # count their brighter interiors again, or collapse adjacent kan faces.
    return kept + [
        p for p in sorted(set(added)) if not any(_same_side_face(p, b) for b in kept)
    ]


def blue_paper(im):
    """Recognize the blue paper tint when a player points at an identical tile."""
    b, g, r = cv2.split(im)
    return (
        (b > 168)
        & (g > 143)
        & (r >= 99)
        & (cv2.subtract(b, g) > 13)
        & (cv2.subtract(b, g) < 49)
        & (cv2.subtract(g, r) > 27)
        & (cv2.subtract(g, r) < 76)
    )


def river_tints(im, boxes, scale, top):
    """Recover blue-highlighted discards outside the ordinary white-paper mask."""
    cx = im.shape[1] / 2
    x0, y0 = max(0, round(cx - 0.46 * scale)), max(0, round(top + 0.08 * scale))
    region = im[y0 : round(top + 0.75 * scale), x0 : round(cx + 0.46 * scale)]
    if not region.size:
        return im, boxes
    blue = blue_paper(region)
    if np.count_nonzero(blue) < 0.0003 * scale**2:
        return im, boxes
    _, _, stats, _ = cv2.connectedComponentsWithStats(blue.astype(np.uint8), connectivity=4)
    new = []
    for a, b, w, h, area in stats[1:]:
        if area < 0.0003 * scale**2 or area < 0.34 * w * h:
            continue
        box = (x0 + int(a), y0 + int(b), int(w), int(h))
        if 0.033 < w / scale < 0.092 and 0.018 < h / scale < 0.085:
            new.append(box)
    if not new:
        return im, boxes
    tinted = im.copy()
    for x, y, w, h in new:
        area = tinted[y : y + h, x : x + w]
        # Pointing applies a blue filter to the whole face, including red ink.
        white = np.percentile(area, 84, axis=(0, 1))
        gain = np.clip(222 / np.maximum(white, 1), 0.9, 1.8)
        area[:] = np.minimum(255, area * gain).astype(np.uint8)
    remaining = [old for old in boxes if not any(_nested(old, b) for b in new)]
    return tinted, remaining + new


def _side_reach(a, b):
    # On either side the declaration tile stands upright in screen space.
    # Its exposed bevel at the near end makes it taller than a normal cell.
    return 0.044 < a < 0.061 and 0.034 < b < 0.068 and 0.74 < b / a < 1.29


def _slot(box, center, scale, top):
    """Quantize the *face* in player order, before matching its printed value.

    Perspective changes the transverse pitch from one row to the next.
    Use the top of a face along a side, where bevel height varies with occlusion.
    """
    x, y, w, h = box
    u, v = (x + w / 2 - center) / scale, (y - top) / scale
    a, b = w / scale, h / scale
    if -0.235 < u < 0.46 and 0.49 < v < 0.71 and 0.042 < a < 0.092 and 0.033 < b < 0.081:
        seat = 0
        row = round((v - 0.503) / 0.059)
        pitch = 0.0575 + 0.0016 * row
        col = round((u + 0.006) / pitch + 2.5)
    elif -0.46 < u < 0.197 and 0.08 < v < 0.241 and 0.034 < a < 0.073 and 0.022 < b < 0.062:
        seat = 2
        row = round((0.225 - v) / 0.0405)
        pitch = 0.05 - 0.00095 * row
        col = round(-u / pitch + 2.5)
    elif (
        0.171 < abs(u) < 0.45
        and (0.248 < v < 0.68 if u < 0 else 0.10 < v < 0.486)
        and 0.039 < a < 0.088
        and (0.019 < b < 0.060 or _side_reach(a, b))
    ):
        seat = 3 if u < 0 else 1
        row = round((abs(u) / (1 + 0.48 * (v - 0.28)) - 0.198) / 0.070)
        j = (v - 0.269) / (0.033 + 0.014 * (v - 0.269))
        col = round(j if seat == 3 else 5 - j)
    else:
        return None
    if not 0 <= row <= 3 or not 0 <= col <= 11:
        return None
    extended = (u >= 0.235, v <= 0.248, u <= -0.197, v >= 0.486)[seat]
    if extended and (row != 2 or col < 6):
        return None
    return seat, row, col


def _river_tail(seat, rows, candidates, scale):
    """A 19th discard continues the third row, never an isolated new strip."""
    if not candidates or any(len(row) != 6 for row in rows[:3]):
        return []
    horizontal = seat in (0, 2)
    axis = 0 if horizontal else 1
    step = 1 if seat in (0, 3) else -1
    last = max(rows[2], key=lambda b: step * b[axis])
    line = [last] + sorted(candidates, key=lambda b: step * b[axis])[:6]
    extra = []
    for prev, box in zip(line, line[1:]):
        # Compare adjacent paper edges, allowing for the bevel of the near
        # tile and a wider riichi declaration. Never jump across a missing tile.
        first, second = (prev, box) if step == 1 else (box, prev)
        gap = second[axis] - first[axis] - first[axis + 2]
        if not -0.012 * scale <= gap <= 0.009 * scale:
            break
        if horizontal:
            if abs(prev[1] - box[1]) > 0.008 * scale:
                break
        else:
            dx = box[0] + box[2] / 2 - prev[0] - prev[2] / 2
            if abs(dx + 0.16 * abs(box[1] - prev[1])) > 0.013 * scale:
                break
        extra.append(box)
    return extra


def river_grid(im, boxes, scale, top):
    """Reconcile two independent segmentations within the same perspective grid."""
    cx = im.shape[1] / 2
    primary = {}
    for box in boxes:
        key = _slot(box, cx, scale, top)
        if key is not None:
            primary.setdefault(key, []).append(box)
    # A bevel or a glow can join neighbors in the main pass. Use whiter
    # paper and exclude the green rim, then fill only genuinely vacant cells.
    x0, y0 = max(0, round(cx - 0.46 * scale)), max(0, round(top + 0.08 * scale))
    roi = im[y0 : round(top + 0.75 * scale), x0 : round(cx + 0.46 * scale)]
    if not roi.size:
        return []
    b, g, r = cv2.split(roi)
    lo = cv2.min(b, cv2.min(g, r))
    hi = cv2.max(b, cv2.max(g, r))
    paper = ((lo >= 180) & (hi - lo < 42)).astype(np.uint8)
    # The white core of a cyan lightning effect can connect three different
    # discards. Cut saturated bridges only near the flash in the second pass.
    # Keep the original BGR pixels for reading the ink and the highlight.
    cyan = cv2.inRange(roi, (233, 243, 0), (255, 255, 197))
    flash = None
    if cv2.countNonZero(cyan) > 0.00026 * scale**2:
        span = 2 * max(2, round(0.020 * scale)) + 1
        flash = cv2.dilate(cyan, cv2.getStructuringElement(cv2.MORPH_RECT, (span, span)))
        paper[(hi >= 241) & (flash != 0)] = 0
    _, _, regions, _ = cv2.connectedComponentsWithStats(paper, connectivity=4)
    # Preserve the original borders of single cells. Raise the threshold
    # locally only when a side pair is joined across a downsampled seam.
    parts = []
    # In a full left river, a one-pixel bridge between the near bevels can
    # merge the two bottom faces across columns. Require two independently
    # separated paper regions, aligned in consecutive lanes at the same depth.
    wide = regions[(regions[:, 2] > 0.125 * scale) & (regions[:, 2] < 0.16 * scale)]
    for x, y, w, h, area in wide:
        if not (
            0.031 < h / scale < 0.057
            and 0.26 < (cx - x0 - x - w / 2) / scale < 0.37
            and 0.415 < (y0 + y - top) / scale < 0.48
            and area > 0.34 * w * h
        ):
            continue
        patch = paper[y : y + h, x : x + w] & (lo[y : y + h, x : x + w] >= 186)
        split = cv2.connectedComponentsWithStats(patch, connectivity=4)[2][1:]
        pair = sorted(
            (x + dx, y + dy, a, b, n)
            for dx, dy, a, b, n in split
            if 0.43 * w < a < 0.56 * w and 0.028 * scale < b < 0.053 * scale and n > 0.35 * a * b
        )
        if len(pair) != 2:
            continue
        left, right = pair
        if (
            abs(left[1] - right[1]) > 0.005 * scale
            or abs(left[0] + left[2] - right[0]) > 0.006 * scale
        ):
            continue
        keys = [_slot((x0 + i, y0 + j, a, b), cx, scale, top) for i, j, a, b, _ in pair]
        if keys == [(3, 2, 5), (3, 1, 5)] and not any(k in primary for k in keys):
            parts.extend(pair)
    if scale < 500:
        for x, y, w, h, area in regions[1:]:
            if not (
                0.061 < w / scale < 0.088
                and 0.060 <= h / scale < 0.092
                and area >= 0.35 * w * h
                and 0.17 < abs(x0 + x + w / 2 - cx) / scale < 0.45
            ):
                continue
            patch = paper[y : y + h, x : x + w] & (lo[y : y + h, x : x + w] >= 185)
            split = cv2.connectedComponentsWithStats(patch, connectivity=4)[2][1:]
            pair = sorted(
                (x + dx, y + dy, a, b, n)
                for dx, dy, a, b, n in split
                if a > 0.80 * w and 0.37 * h < b < 0.62 * h and n > 0.30 * a * b
            )
            if len(pair) == 2 and abs(pair[0][1] - pair[1][1]) >= 0.40 * h:
                parts.extend(pair)
    extra = {}
    for x, y, w, h, area in (*regions[1:], *parts):
        if area < 0.00035 * scale**2 or area < 0.30 * w * h:
            continue
        box = (int(x) + x0, int(y) + y0, int(w), int(h))
        key = _slot(box, cx, scale, top)
        if key is None:
            continue
        if key in primary:
            # At low resolution a bright green rim may merge with both
            # sides of a turned declaration. Use the neutral paper only
            # if it spans the same rows and both discarded margins glow.
            if (
                scale < 600
                and key[0] in (1, 3)
                and len(primary[key]) == 1
                and _side_reach(w / scale, h / scale)
            ):
                ox, oy, ow, oh = primary[key][0]
                left, right = box[0], box[0] + box[2]
                if (
                    0.061 < ow / scale < 0.088
                    and 0.64 < w / ow < 0.86
                    and abs(oy - box[1]) + abs(oh - h) <= 2
                    and ox < left
                    and right < ox + ow
                ):
                    edges = im[oy : oy + oh, ox : ox + ow].astype(np.int16)
                    blue, green, red = cv2.split(edges)
                    lit = (green > 175) & (green - red > 34) & (green - blue > 8)
                    both = (lit[:, : left - ox].mean(axis=1) >= 0.5) & (
                        lit[:, right - ox :].mean(axis=1) >= 0.5
                    )
                    if both.any():
                        primary[key] = [box]
            continue
        seat, row, col = key
        # An overexposed upright tile may leave just the narrow bevel.
        # It cannot be an ordinary sideways discard or a complete declaration.
        if (
            flash is not None
            and seat in (1, 3)
            and w / scale <= 0.061
            and not _side_reach(w / scale, h / scale)
            and flash[y : y + h, x : x + w].any()
        ):
            continue
        if (seat in (1, 3) and h / scale > 0.053 and not _side_reach(w / scale, h / scale)) or (
            seat == 2 and h / scale > 0.050
        ):
            continue
        if key in extra or any(
            _nested(box, old) or _nested(old, box)
            for k, faces in primary.items()
            if k[:2] == key[:2]
            for old in faces
        ):
            continue
        extra[key] = [box]
    # Retain geometric order within each row. A riichi tile changes the
    # following pitch and two different faces can straddle one column.
    rows = [[[] for _ in range(4)] for _ in range(4)]
    tails = [[] for _ in range(4)]
    out = []
    for (seat, row, col), faces in (*primary.items(), *extra.items()):
        if row == 2 and col >= 6:
            tails[seat].extend(faces)
        else:
            rows[seat][row].extend(faces)
            out.extend(faces)
    for seat, candidates in enumerate(tails):
        out.extend(_river_tail(seat, rows[seat], candidates, scale))
    return out
