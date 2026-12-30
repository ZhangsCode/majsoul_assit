"""Meld detection, including stacked and face-down kans."""

import cv2
import numpy as np
from core.contracts import Issue

from .clip import exposed_source
from .grid import side_cells, side_lane
from .tiles import _check_man, _man_evidence, _match, _normal, _orient


def _far_numeral(im, cut, shear, name, score):
    """Re-read black strokes separately from the red suit on short, inverted tiles."""
    x, y, w, h = cut
    if name not in ("2m", "3m", "5m") or score >= 0.82 or y == 0 or h < 11:
        return name, score
    # The red 萬 dominates full-face matching. Require consistent black digits
    # across shifted bevels before considering the legality of any group.
    votes = []
    for top, bottom in ((-1, 0), (0, -1), (0, 0), (1, 0), (0, 1)):
        face = _orient(im, (x, y + top, w, h + bottom - top), -2, shear, pad=0.06)
        e = _man_evidence(face)
        if e and e[1] >= 0.80 and e[2] >= 0.05:
            votes.append(e)
    if len(votes) < 2 or len({v[0] for v in votes}) != 1:
        return name, score
    rank = votes[0][0]
    if (name, rank) not in (("3m", "2m"), ("2m", "3m"), ("5m", "3m")):
        return name, score
    if max(q for _, q, _ in votes) < 0.82 or max(g for _, _, g in votes) < (
        0.06 if rank == "3m" else 0.13
    ):
        return name, score
    return rank, round(min(q for _, q, _ in votes), 3)


def _partition(tiles):
    """Return a legal decomposition of exposed tiles, allowing sideways calls."""
    if not tiles:
        return []
    for n in (4, 3):
        if len(tiles) < n:
            continue
        group = sorted(tiles[:n], key=_normal)
        vals = [_normal(t) for t in group]
        runs = (
            n == 3
            and vals[0][1] != "z"
            and len({t[1] for t in vals}) == 1
            and int(vals[0][0]) + 2 == int(vals[1][0]) + 1 == int(vals[2][0])
        )
        if runs or len(set(vals)) == 1:
            tail = _partition(tiles[n:])
            if tail is not None:
                return [group] + tail
    return None


def _paired_backs(im, first, second, scale):
    """Verify both face-down caps of an ankan. Two matching faces alone
    could be an incomplete pon. Look for two distinct, similarly colored
    objects one local tile pitch outside the detected pair.
    """
    x, y, w, h = first
    X, Y, W, H = second
    pitch = (X + 0.5 * W) - (x + 0.5 * w)
    if not (0.051 * scale < pitch < 0.079 * scale and abs(Y - y) < 0.013 * scale):
        return False
    if max(w / h, W / H) > 1.22:
        return False
    color = []
    for center in (x + w * 0.5 - pitch, X + W * 0.5 + pitch):
        left, right = round(center - 0.27 * pitch), round(center + 0.27 * pitch)
        start, end = round(y + 0.014 * scale), round(y + 0.056 * scale)
        if left < 0 or right > im.shape[1] or start < 0 or end > im.shape[0]:
            return False
        area = im[start:end, left:right]
        hsv = cv2.cvtColor(area, cv2.COLOR_BGR2HSV)
        # Colored backs have a brighter, saturated center. Also require
        # contrast with felt above so matching desk colors can't pass.
        if np.mean((hsv[..., 1] > 42) & (hsv[..., 2] > 80)) < 0.62:
            return False
        median = np.median(area.reshape(-1, 3), axis=0)
        above = im[round(y - 0.044 * scale) : round(y - 0.014 * scale), left:right]
        if (
            not above.size
            or np.linalg.norm(np.median(above.reshape(-1, 3), axis=0) - median) < 32
        ):
            return False
        color.append(median)
    return np.linalg.norm(color[0] - color[1]) < 38


def _restore_closed_kans(im, rows, scale, warnings):
    """Expand ankan pairs before legal grouping, preserving mixed calls."""
    flags = set()
    expanded = []
    i = 0
    while i < len(rows):
        axis, name, score, box = rows[i]
        expanded.append((axis, name, score))
        if i + 1 < len(rows):
            axis2, other, score2, box2 = rows[i + 1]
            if (
                _normal(name) == _normal(other)
                and min(score, score2) > 0.55
                and _paired_backs(im, box, box2, scale)
            ):
                tile = _normal(name)
                flags.add(tile)
                expanded.extend(
                    [(axis2, other, score2), (axis2, tile, score), (axis2, tile, score2)]
                )
                if tile.startswith("5") and tile[1] != "z" and name == other:
                    warnings.append(Issue("redKan", 0))
                i += 2
                continue
        i += 1
    return expanded, flags


def _opponent_caps(im, seat, rows, scale):
    """Two aligned faces of the same rank between distinct green backs."""
    if len(rows) != 2:
        return False
    names = [row[1] for row in rows]
    tile = _normal(names[0])
    if _normal(names[1]) != tile:
        return False
    if tile in {"5m", "5s", "5p"}:
        # Exactly one red five must be visible. Never infer it behind a cap.
        red = "0" + tile[1]
        if set(names) != {red, tile} or rows[names.index(tile)][2] < 0.65:
            return False
        _, _, confidence, (rx, ry, rw, rh) = rows[names.index(red)]
        if confidence < (0.56 if red == "0s" else 0.65):
            return False
        face = im[ry : ry + rh, rx : rx + rw].astype(np.int16)
        if np.mean((face[..., 2] - face[..., 1]) > 65) < 0.06:
            return False
    elif min(r[2] for r in rows) < 0.65:
        return False
    _, _, _, (x, y, w, h) = rows[0]
    _, _, _, (a, b, c, d) = rows[1]
    dx, dy = a + (c - w) / 2 - x, b + (d - h) / 2 - y
    if seat == 2:
        if not (0.039 < dx / scale < 0.053 and abs(dy) < 0.009 * scale):
            return False
    elif not (0.021 < dy / scale < 0.059 and 0.14 < dx / dy * (1 if seat == 1 else -1) < 0.54):
        return False
    colors = []
    for t in (-1, 2):
        cx, cy = round(x + w / 2 + t * dx), round(y + 0.43 * h + t * dy)
        rx, ry = round(w * 0.29), round(min(h, dy if seat != 2 else h) * 0.3)
        if cx < rx or cy < ry or cy + ry >= im.shape[0] or cx + rx >= im.shape[1]:
            return False
        patch = im[cy - ry : cy + ry, cx - rx : cx + rx].astype(np.int16)
        blue, green, red = cv2.split(patch)
        back = (
            (green > 82)
            & (red > 65)
            & (green - blue > 28)
            & (green - red > 3)
            & (green - red < 52)
        )
        if back.mean() < 0.78 or green.std() < 5:
            return False
        colors.append(np.median(patch.reshape(-1, 3), axis=0))
    return np.linalg.norm(colors[0] - colors[1]) < 28


def _expand_opponent_kans(im, seat, rows, scale):
    """Preserve the neighboring face boxes while expanding a confirmed pair."""
    expanded, closed = [], []
    i = 0
    while i < len(rows):
        pair = rows[i : i + 2]
        if not _opponent_caps(im, seat, pair, scale):
            expanded.append(rows[i])
            i += 1
            continue
        tile = _normal(pair[0][1])
        closed.append(sorted(r[1] for r in pair) + [tile, tile])
        expanded.extend(sorted(pair, key=lambda r: r[1]))
        # Empty boxes cannot have independent numeral evidence.
        expanded.extend((pair[1][0], tile, pair[1][2], ()) for _ in range(2))
        i += 2
    return expanded, closed


def _melds(
    im,
    boxes,
    scale,
    top,
    hand_boxes,
    warnings,
    concealed=None,
    *,
    face_boxes=None,
    opponent_ankan=None,
    history=(),
):
    boxes = side_cells(im, boxes, scale, top)
    center = im.shape[1] / 2
    candidates = [[], [], [], []]
    alternatives = {}
    own_right = max(b[0] + b[2] for b in hand_boxes)
    own_upper = []
    # At small scales a bevel can connect faces across several open sets.
    # Split only if each part has a plausible measured width and spacing.
    fragments = []
    for x, y, w, h in boxes:
        v = (y + h / 2 - top) / scale
        u = (x + w / 2 - center) / scale
        if (
            -0.61 < u < 0.18
            and 0.016 < v < 0.09
            and 0.086 <= w / scale < 0.78
            and 0.032 < h / scale < 0.053
        ):
            # At low resolution a single bevel can link several consecutive
            # tiles, even across calls. Recover *measured* interiors only.
            for th in (172, 185, 196):
                mask = cv2.inRange(im[y : y + h, x : x + w], (th,) * 3, (255,) * 3)
                parts = sorted(
                    (int(dx), int(dy), int(a), int(b))
                    for dx, dy, a, b, area in cv2.connectedComponentsWithStats(
                        mask, connectivity=4
                    )[2][1:]
                    if 0.036 < a / scale < 0.066
                    and 0.019 < b / scale < 0.053
                    and area > 0.32 * a * b
                )
                if (
                    2 <= len(parts) <= 16
                    and parts[0][0] < 0.008 * scale
                    and parts[-1][0] + parts[-1][2] > w - 0.008 * scale
                    and all(
                        abs(p[1] - q[1]) <= 0.006 * scale
                        and abs(p[0] + p[2] - q[0]) < 0.008 * scale
                        for p, q in zip(parts, parts[1:])
                    )
                ):
                    for dx, dy, a, b in parts:
                        # Use the horizontal pitch to distinguish an upright
                        # card losing its bevel from a genuinely turned tile.
                        height = min(
                            h - dy, round((0.032 if a / scale > 0.054 else 0.042) * scale)
                        )
                        fragments.append((x + dx, y, a, min(h, height + dy)))
                    break
            continue
        if not (
            x > own_right
            and 0.866 < v < 0.921
            and 0.069 < w / scale < 0.128
            and 0.096 < h / scale < 0.136
        ):
            continue
        if any(
            abs(x0 - x) < 0.025 * scale
            and abs(y0 - y) < 0.018 * scale
            and 0.034 < h0 / scale < 0.076
            for x0, y0, _, h0 in boxes
        ):
            continue
        cut_y = min(round(0.052 * scale), h // 2)
        fragments.extend([(x, y, w, cut_y), (x, y + cut_y, w, h - cut_y)])
    for box in boxes + fragments:
        x, y, w, h = box
        u = (x + w / 2 - center) / scale
        v = (y + h / 2 - top) / scale
        a, b = w / scale, h / scale
        if (
            x > own_right
            and u > -0.16
            and 0.813 < v < 0.969
            and 0.047 < a < 0.128
            and 0.034 < b < 0.099
        ):
            # The 3D tabletop widens a vertical tile's bounding box in
            # proportion to its distance from the center. Both rotations
            # can be wider than 0.071×scale; compare aspect ratios instead.
            seat, axis = 0, x
            sideways = w / h > 1.22
            if v < 0.888:
                # A promoted kan has a second horizontal tile above the
                # original sideways pon. Accept it only as part of a stack.
                if sideways:
                    own_upper.append(box)
                continue
            expected = 0.052 if sideways else 0.069
            shear = u * (0.30 if sideways else 0.39)
        elif -0.61 < u < 0.18 and 0.016 < v < 0.09 and 0.032 < a < 0.086 and 0.021 < b < 0.063:
            seat, axis, shear = 2, x, 0.44 * u
            sideways = w / h > 1.32
            expected = 0.025 if sideways else 0.032
        elif 0.46 < u < 0.88 and side_lane(u, v) and 0.039 < a < 0.10 and 0.016 < b < 0.078:
            seat, axis, shear = 1, y, 0.54 * u
            sideways = a < 0.055 + 0.035 * v and b / a > 0.59
            expected = (0.023 + v * 0.030) * (1.31 if sideways else 1)
        elif -0.88 < u < -0.47 and side_lane(u, v) and 0.048 < a < 0.115 and 0.03 < b < 0.092:
            seat, axis, shear = 3, y, 0.4 * u
            sideways = a < 0.055 + 0.04 * v and b / a > 0.64
            expected = (0.021 + v * 0.034) * (1.3 if sideways else 1)
        else:
            continue
        cut = (x, y, w, min(h, round(expected * scale)))
        source = im
        if seat:
            source = exposed_source(
                im, history, cut, scale, top, upright=(seat == 2) != sideways
            )
        face = _orient(source, cut, -seat, shear, pad=0.055 if seat == 2 else 0.065)
        if np.mean((face.min(axis=2) > 145) & (np.ptp(face, axis=2) < 55)) < 0.32:
            continue
        turns = (1, 3) if sideways else (0,)
        name, score = _match(face, turns)
        if seat == 0 and score < 0.80:
            # Flat skins have almost no skew. Retry the straight crop and
            # two nearby perspectives, preserving sideways orientation.
            name, score = max(
                [(name, score)]
                + [
                    _match(_orient(im, cut, 0, shear=sh, pad=0.060), turns)
                    for sh in (0.0, shear * 0.73, shear * 1.19)
                ],
                key=lambda t: t[1],
            )
        elif seat and score < 0.69:
            name, score = max(
                [(name, score)]
                + [
                    _match(
                        _orient(
                            source,
                            (x, y, w, max(1, min(h, cut[3] + adjust))),
                            -seat,
                            shear=shear * tilt,
                            pad=pad,
                        ),
                        turns,
                    )
                    for adjust, tilt, pad in (
                        (-1, 0.91, 0.06),
                        (1, 1.08, 0.05),
                        (0, 0.82, 0.045),
                        (-1, 1.1, 0.035),
                    )
                ],
                key=lambda t: t[1],
            )
            if seat == 2 and score < 0.68 and y > 0:
                # At the far edge even one missing scanline can erase a
                # digit stroke. Test an outward 1-pixel crop as well.
                name, score = max(
                    [(name, score)]
                    + [
                        _match(
                            _orient(
                                source, (x, y - 1, w, cut[3] + 1), -seat, shear=shear, pad=p
                            ),
                            turns,
                        )
                        for p in (0.026, 0.045)
                    ],
                    key=lambda t: t[1],
                )
        if seat == 2 and not sideways:
            name, score = _far_numeral(source, cut, shear, name, score)
        if seat and name.endswith("m") and name != "0m" and score < 0.82:
            variants = [face]
            if score < 0.65 and y > 0:
                variants.extend(
                    _orient(source, (x, y - 1, w, cut[3]), -seat, shear * t, pad=p)
                    for t, p in ((0.85, 0.09), (1.12, 0.06))
                )
            for test in variants:
                for rotation in turns:
                    digit, confidence = _check_man(
                        np.rot90(test, rotation), name, score, corroborated=True
                    )
                    if digit != name and confidence >= 0.84:
                        alternatives.setdefault(tuple(box), set()).add(digit)
        # In a synchronized sweep all three fives can lose their red
        # centres at once. Agreement of three weak fours is insufficient.
        if seat in (1, 3) and score < 0.65 and np.mean(face.min(2) > 236) > 0.065:
            score = min(score, 0.48)
        candidates[seat].append((axis, name, score, box))
    for x, y, w, h in own_upper:
        for axis, name, score, (x0, y0, w0, h0) in candidates[0]:
            if (
                w0 / h0 > 1.22
                and abs(x + w / 2 - x0 - w0 / 2) < 0.032 * scale
                and 0.034 * scale < y0 - y < 0.073 * scale
            ):
                cut = (x, y, w, min(h, round(0.052 * scale)))
                shear = 0.30 * (x + w / 2 - center) / scale
                n, s = max(
                    (
                        _match(_orient(im, cut, shear=sh, pad=0.06), (1, 3))
                        for sh in (0.0, shear, shear * 0.76)
                    ),
                    key=lambda pair: pair[1],
                )
                if _normal(n) == _normal(name) and s > 0.50:
                    candidates[0].append((axis, n, s, (x, y, w, h)))
                else:
                    warnings.append(Issue("meld", 0))
                break
    result = []
    for seat, rows in enumerate(candidates):
        rows.sort()
        if seat in (1, 3) and len(rows) >= 5:
            # An emote can generate two tiny weak detections even if there
            # is already a genuine set. Keep a contiguous anchored group.
            strip = rows if seat == 1 else rows[::-1]
            for j in range(3, len(strip) - 1):
                group, stray = strip[:j], strip[j:]
                if (
                    abs(group[-1][0] - stray[0][0]) > 0.16 * scale
                    and max(r[2] for r in stray) < 0.40
                    and min(r[2] for r in group) > 0.65
                    and all(abs(p[0] - q[0]) < 0.10 * scale for p, q in zip(group, group[1:]))
                    and _partition([r[1] for r in sorted(group)])
                ):
                    rows = sorted(group)
                    break
        # Animated emotes can cover the *middle* of a side lane. The first
        # exposed set must touch its anchor at the far/near end. Two weak
        # fragments nowhere near it cannot form even a concealed kan.
        if rows and seat in (1, 3) and max(r[2] for r in rows) < 0.40:
            if (seat == 3 and rows[-1][0] < top + 0.69 * scale) or (
                seat == 1 and rows[0][0] > top + 0.17 * scale
            ):
                rows = []
        if not rows:
            result.append([])
            continue
        if len(rows) > 16:
            result.append([])
            warnings.append(Issue("meld", seat))
            continue
        visible_boxes = [r[3] for r in rows]
        closed = []
        if seat and opponent_ankan is not None:
            rows, closed = _expand_opponent_kans(im, seat, rows, scale)
        measured = [r[3] for r in rows]
        if seat == 0:
            rows, closed_faces = _restore_closed_kans(im, rows, scale, warnings)
        else:
            rows = [r[:3] for r in rows]
        tiles = [name for _, name, _ in rows]
        if seat and _partition(tiles) is None:
            for j, box in enumerate(measured):
                alts = alternatives.get(tuple(box), ())
                if rows[j][2] < 0.65 and len(alts) == 1 and next(iter(alts)) in tiles:
                    tiles[j] = next(iter(alts))
        if any(name != tiles[0] for name in tiles) and len(tiles) == 3:
            # Accept an unambiguous pon correction only if two readings agree
            # and the third is weak; surface the correction for manual review.
            reliable = [_normal(n) for _, n, s in rows if s > 0.58]
            if (
                len(reliable) == 2
                and reliable[0] == reliable[1]
                and min(r[2] for r in rows) < 0.42
            ):
                tiles = [n if s > 0.58 else reliable[0] for _, n, s in rows]
        # Confirmed concealed kans already have four entries. Leave a bare
        # pair ungrouped: the third tile of a pon may be under a moving arm.
        groups = _partition(tiles)
        if not groups and seat and len(rows) >= 3 and len(rows) == len(tiles):
            # Consider a single, independently confirmed numeral correction.
            # Do not fill a missing face by copying a neighbouring pon.
            legal = []
            for i, box in enumerate(measured):
                for replacement in alternatives.get(tuple(box), ()):
                    revised = _partition(tiles[:i] + [replacement] + tiles[i + 1 :])
                    if revised:
                        legal.append(revised)
            if len(legal) == 1:
                groups = legal[0]
        if not groups and not closed and len(rows) > 3 and seat in (1, 3):
            # A player avatar or the end of the wall occasionally enters
            # the outer edge of the strip. Drop a weak isolated detection
            # only if the remaining group is both contiguous and legal.
            pos = -1 if seat == 1 else 0
            neighbor = -2 if seat == 1 else 1
            if rows[pos][2] < 0.50 and abs(rows[pos][0] - rows[neighbor][0]) > 0.10 * scale:
                rows = rows[:-1] if seat == 1 else rows[1:]
                visible_boxes.pop(pos)
                groups = _partition([r[1] for r in rows])
        if not groups or any(g not in groups for g in closed) or len(groups) > 4:
            if len(rows) >= 2:
                warnings.append(Issue("meld", seat))
            result.append([])
        else:
            result.append(groups)
            if closed:
                opponent_ankan.extend((seat, g) for g in closed)
            if face_boxes is not None:
                # Annotate only measured faces. Hidden kan caps have no face box.
                face_boxes[seat] = visible_boxes
            if not seat and concealed is not None:
                concealed.extend(len(g) == 4 and _normal(g[0]) in closed_faces for g in groups)
            if min(r[2] for r in rows) < 0.49:
                warnings.append(Issue("meld", seat))
    return result
