"""Detect the concealed hand, dora indicators, four rivers and melds."""

from collections import Counter

import numpy as np
from core.contracts import Issue, bonus_faces

from .choices import bright_face, read_choices
from .clip import clear_glints, clear_river_marks, exposed_source
from .grid import fit_hand_cells, hand_grid, red_glint, reflected_face, river_grid, river_tints
from .melds import _melds, _far_numeral as _check_inverted_man
from .tiles import (
    _boxes,
    _check_bamboo,
    _check_man,
    _man_evidence,
    _match,
    _normal,
    _orient,
    paper_visible,
)
from .reflections import lit_bonus
from .scoreboard import read_table_info


def _compact(tiles):
    """Preserve draw, discard and indicator order, including red fives."""
    out, prev = "", ""
    for digit, suit in tiles:
        if prev and suit != prev:
            out += prev
        out += digit
        prev = suit
    return out + prev


def _hand_boxes(im, boxes):
    h, w = im.shape[:2]
    s = min(w * 9 / 16, h)
    candidates = sorted(
        (x, y, a, b)
        for x, y, a, b in boxes
        if 0.065 * s < a < 0.102 * s
        and 0.094 * s < b < 0.153 * s
        and y > 0.62 * h
        and 1.26 < b / a < 1.87
    )
    if not candidates or candidates[0][0] < w * 0.015:
        raise ValueError("未定位到手牌。")
    candidates = hand_grid(im, candidates, s)
    center = w / 2
    starts = [a for a in candidates if abs(a[0] - (center - 0.682 * s)) < 0.15 * s]
    if not starts:
        raise ValueError("未定位到完整手牌。")
    x, y, bw, bh = starts[0]
    scale = (center - x) / 0.682
    # In the Steam desktop version hovering raises a tile by 4.5% of the table height.
    band = []
    for b in candidates:
        if b[0] < x or abs(b[1] + b[3] - y - bh) >= 0.065 * scale:
            continue
        # An added kan's two stacked tiles have roughly the dimensions of
        # one standing tile, but sit beyond the gap after the concealed hand.
        if band and b[0] - band[-1][0] > 0.154 * scale:
            break
        band.append(b)
    if len(band) > 14:
        raise ValueError("手牌区受到遮挡。")
    bottoms = [b[1] + b[3] for b in band]
    bottom = float(max(bottoms) if len(band) == 2 else np.median(bottoms)) + 0.008 * scale
    return fit_hand_cells(im, band), scale, bottom - scale


def _dora(im, boxes, scale, top, warnings):
    candidates = sorted(
        b
        for b in boxes
        # Five face-up indicators occupy one row. At small widths the
        # emblem on the far wall otherwise resembles a sixth indicator.
        if b[0] < min(im.shape[1] * 0.20, scale * 0.30)
        and 0.012 <= (b[1] - top) / scale < 0.075
        and 0.032 < b[2] / scale < 0.057
        and 0.052 < b[3] / scale < 0.087
        and 1.17 < b[3] / b[2] < 1.83
    )
    values = [_match(_orient(im, b)) for b in candidates[:5]]
    contiguous = all(
        0.039 * scale < b[0] - a[0] < 0.065 * scale and abs(a[1] - b[1]) < 0.012 * scale
        for a, b in zip(candidates, candidates[1:])
    )
    if (
        not values
        or not contiguous
        or candidates[0][0] > 0.060 * scale
        or any(x[1] < 0.65 for x in values)
    ):
        warnings.append(Issue("dora"))
    return [x[0] for x in values]


def _far_green(im, cut, shear, readings):
    """Separate green stalks from a dark seam on a small inverted discard."""
    x, y, w, h = cut
    matches = []
    for end in (-1, 0):
        face = _orient(im, (x, y - 1, w, h + 1 + end), -2, shear, pad=0.032)
        b, g, r = face.astype(np.int16).transpose(2, 0, 1)
        green = (g - r > 13) & (g - b > 4)
        # Red centres distinguish 5/7/9 from geometrically similar faces.
        if (
            np.mean(r - g > 26) > 0.005
            or min(q.mean() for q in np.array_split(green, 4)) < 0.09
        ):
            return None
        ink = np.where(green[:, :, None], face, 220).astype(np.uint8)
        code, score = _match(ink, resolution=(18, 15))
        if score < 0.74 or code not in ("2s", "3s", "4s", "6s", "8s"):
            return None
        matches.append((code, score))
    code, score = min(matches, key=lambda r: r[1])
    # Both masks and at least two ordinary full-face placements must agree.
    if (
        all(label == code for label, _ in matches)
        and sum(n == code and q >= 0.55 for n, q in readings) >= 2
        and not any(n != code and q >= 0.54 for n, q in readings)
    ):
        return code, score
    return None


def _side_man(im, cut, seat, shear):
    """Distinguish 三 from 五 when the side bevel crosses the numeral."""
    x, y, w, h = cut
    if not y or h < 11:
        return None
    views = [
        _orient(im, (x, y + start, w, h + end - start), -seat, shear, pad=0.04)
        for start, end in ((0, 0), (-1, 0), (0, -1), (-1, -1))
    ]
    digits = [_man_evidence(v) for v in views]
    if not all(digits):
        return None
    full = [_match(v) for v in views]
    if all(n == "3m" and q >= 0.88 and gap > 0.11 for n, q, gap in digits):
        if any(n == "3m" and q >= 0.60 for n, q in full[2:]) and not any(
            n != "3m" and q > 0.59 for n, q in full
        ):
            return "3m", round(min(q for _, q, _ in digits), 3)
    # On a blurred five the left stroke may fall outside the default crop.
    # Require the full face on all four views and both wider numerals.
    if (
        all(n == "5m" for n, _ in full)
        and min(q for _, q in full[2:]) >= 0.68
        and all(n == "5m" and q >= 0.78 and gap >= 0.01 for n, q, gap in digits[1::2])
    ):
        return "5m", min(q for _, q in full[2:])
    return None


def _retry_river(im, cut, seat, shear, turns, name, score):
    """Resolve low-resolution border or pointer interference by independent crops."""
    x, y, w, h = cut
    if y <= 0 or h < 11:
        return name, score
    placements = [(-1, -1), (0, -1), (-1, 0)]
    if seat in (1, 3) and turns == (0,) and h >= 18:
        # After rotating a side tile, a shadow along its bottom becomes
        # a vertical ink stroke. Trim just that edge at two top positions.
        edge = max(2, round(0.065 * h))
        placements.extend(((0, -edge), (-1, -edge)))
    readings = []
    # At the far edge, three pixels on the normalized face can include
    # the seam while five already erases the outer stalks. Sample the
    # intermediate inset too, with the same cross-placement checks.
    insets = (0.032, 0.050, 0.060, 0.090) if seat == 2 else (0.032, 0.060, 0.090)
    if seat in (1, 3) and h <= 19 and turns == (0,):
        insets = (0.032, 0.04, 0.05, 0.060, 0.090)
    for shift, end in placements:
        for pad in insets:
            # Inset the other edges independently to keep the outer pips.
            face = _orient(im, (x, y + shift, w, h + end - shift), -seat, shear, pad=pad)
            readings.append(_match(face, turns))
            if seat == 2 and h <= 21:
                readings.append(_match(face, turns, resolution=(18, 15)))
    per_crop = len(readings) // len(placements)
    supports = [
        max(readings[i : i + per_crop], key=lambda r: r[1])
        for i in range(0, len(readings), per_crop)
    ]
    readings.sort(key=lambda r: -r[1])
    best, quality = readings[0]
    # Require agreement in both placements, not just a lucky high maximum.
    if (
        quality >= 0.65
        and min(q for _, q in readings[:3]) >= 0.60
        and all(n == best for n, _ in readings[:3])
        and sum(n == best and q >= 0.55 for n, q in supports) >= 2
        and all(n == best or q < quality - 0.12 for n, q in readings)
        and (best != "5z" or sum(n == "5z" for n, _ in readings) >= 4)
        and (name[0] != "0" or name == best)
    ):
        return best, quality
    if seat == 2 and turns == (0,) and h <= 26 and not name.startswith("0"):
        return _far_green(im, cut, shear, supports) or (name, score)
    return name, score


def _small_far_man(im, box, shear):
    """Check a tiny inverted 二 or 三 against both the numeral and the whole face."""
    x, y, w, h = box
    # The top boundary of a screen-space box can cut through 萬. The
    # opposite edge can include a dark seam just above the rotated digit.
    views = [
        _orient(im, (x, y + start, w, h - start + end), -2, shear, pad=0.026)
        for start, end in ((-1, 0), (-1, -1), (0, -1))
    ]
    digits = [_man_evidence(v[1:-1, 1:-1]) for v in views]
    if not all(digits) or len({d[0] for d in digits}) != 1:
        return None
    code = digits[0][0]
    if code not in ("2m", "3m") or any(q < 0.75 or gap < 0.06 for _, q, gap in digits):
        return None
    if sum(gap >= 0.09 for _, _, gap in digits) < 2:
        return None
    # A clear digit on all three crops still needs a full-face match.
    # For blurrier numerals require both full-face placements to agree.
    required = 1 if all(q >= 0.84 and gap >= 0.13 for _, q, gap in digits) else 2
    for view in views[:2]:
        matches = map(_match, (view, view[1:-1, 1:-1], view[3:-3, 3:-3]))
        if any(n == code and q >= 0.59 for n, q in matches):
            required -= 1
    if required > 0:
        return None
    return code, round(min(q for _, q, _ in digits), 3)


def _far_numeral(im, box, shear, bonus):
    """Require aligned black digits even when the lower red suit is washed out."""
    x, y, w, h = box
    if y < 1 or not any(code.endswith("m") for code in bonus):
        return None
    # A one-pixel change at this distance can expose or hide the bevel.
    views = [
        _orient(im, (x, y + start, w, h - start + end), -2, shear, pad=0.015)
        for start, end in ((0, 0), (-1, 0), (-1, -1))
    ]
    digits = [_man_evidence(view) for view in views]
    if not all(digits) or len({d[0] for d in digits}) != 1:
        return None
    code = digits[0][0]
    if code not in bonus:
        return None
    # Between glints the numeral alone must be distinct on all three views.
    quality = min(d[1] for d in digits)
    gap = min(d[2] for d in digits)
    if quality >= 0.87 and gap >= 0.08:
        return code, round(quality, 3)
    if quality < 0.73 or gap < 0.03:
        return None
    # During the sweep also require a full-face match on two placements.
    views.append(_orient(im, (x, y, w, h + 1), -2, shear, pad=0.015))
    reflected = [lit_bonus(v, bonus, river=True) for v in views]
    hits = [r[1] for r in reflected if r and r[0] == code]
    return (code, min(hits)) if len(hits) >= 2 else None


def _pointer_man(face):
    """Check an exposed black numeral above a partly covered red 萬.

    The pointer below a left-side discard becomes a yellow patch on the
    lower left after rotation. Never infer a five from its numeral alone.
    """
    b, g, r = face.astype(np.int16).transpose(2, 0, 1)
    gold = (g > 211) & (g - b > 40) & (r > 105)
    if not 0.045 < gold.mean() < 0.17:
        return None
    y, x = np.where(gold)
    h, w = gold.shape
    if not (
        y.min() > 0.48 * h
        and x.max() < 0.68 * w
        and 0.24 * w < np.ptp(x) < 0.54 * w
        and np.ptp(y) > 0.28 * h
    ):
        return None
    red = (r - g > 52) & (g < 145)
    # Require exposed red strokes both above and below the arrow tip.
    if any(part.mean() < 0.025 for part in np.array_split(red[h // 2 :], 2)):
        return None
    views = (face, face[1:-2, 2:-1], face[2:-1, 1:-2])
    digits = [_man_evidence(v) for v in views]
    if not all(digits):
        return None
    code = digits[0][0]
    if code == "5m" or any(n != code or q < 0.82 or gap < 0.20 for n, q, gap in digits):
        return None
    return code, round(min(q for _, q, _ in digits), 3)


def _rivers(im, boxes, scale, top, warnings, bonus=(), history=()):
    # The four rows follow a slight perspective. Project side columns back
    # onto a straight line before sorting each player's discards.
    im, boxes = river_tints(im, boxes, scale, top)
    boxes = river_grid(im, boxes, scale, top)
    im = clear_river_marks(im, history, boxes, scale, top)
    buckets = [[], [], [], []]
    weak_left = {}
    center = im.shape[1] / 2
    for box in boxes:
        x, y, w, h = box
        u = (x + w / 2 - center) / scale
        v = (y + h / 2 - top) / scale
        a, b = w / scale, h / scale
        if -0.232 < u < 0.46 and 0.50 < v < 0.745 and 0.043 < a < 0.091 and 0.032 < b < 0.083:
            seat, n = 0, round((v - 0.532) / 0.059)
            sideways = a > 0.069
            shear = 0.38 * u
            rank = (n, u)
            expected = (0.054 + 0.0035 * n) * (0.78 if sideways else 1)
        elif (
            -0.46 < u < 0.196 and 0.085 < v < 0.267 and 0.035 < a < 0.073 and 0.022 < b < 0.062
        ):
            seat, n = 2, round((0.245 - v) / 0.041)
            sideways = a > 0.055
            shear = 0.4 * u
            rank = (n, -u)
            expected = (0.039 - 0.0015 * n) * (0.77 if sideways else 1)
        elif (
            0.17 < abs(u) < 0.45
            and (0.248 < v < 0.72 if u < 0 else 0.10 < v < 0.51)
            and 0.039 < a < 0.088
            and 0.019 < b < 0.076
        ):
            seat = 3 if u < 0 else 1
            n = round((abs(u) / (1 + 0.48 * (v - 0.28)) - 0.198) / 0.07)
            sideways = a < 0.061 and b / a > 0.74
            shear = 0.51 * u
            rank = (n, v if u < 0 else -v)
            expected = (0.032 + 0.034 * (v - 0.28)) * (1.28 if sideways else 1.0)
        else:
            continue
        # Blue hover paper was color-corrected by river_tints above.
        if not paper_visible(im, box):
            continue
        # Ignore the bevel below the tile, especially on the last row.
        h = min(h, round(expected * scale))
        cut = (x, y, w, h)
        upright = (seat in (0, 2)) != sideways
        source = exposed_source(im, history, cut, scale, top, upright=upright)
        face = _orient(source, cut, -seat, shear, pad=0.04)
        name, score = _match(face, (1, 3) if sideways else (0,))
        if score < 0.76:
            choices = [(name, score)] + [
                _match(_orient(source, cut, -seat, shear, pad=p), (1, 3) if sideways else (0,))
                for p in (0.026, 0.075)
            ]
            name, score = max(choices, key=lambda t: t[1])
            if any(t[0] != name and t[1] >= score - 0.20 for t in choices):
                # Prefer the well-centered crop if margins change the reading.
                name, score = choices[0][0], 0.52
        if not sideways:
            side = None
            if seat in (1, 3) and name in ("3m", "5m", "7m") and score < 0.78:
                side = _side_man(source, cut, seat, shear)
            name, score = side or _check_man(face, name, score)
            name, score = _check_bamboo(face, name, score)
            if seat == 2 and name == "5m" and score < 0.80:
                # The inverted 萬 can dominate matching on the second row.
                # Confirm the black numeral on multiple independent crops.
                digit, quality = _check_inverted_man(source, cut, shear, name, score)
                if digit == "3m" and quality >= 0.86:
                    name, score = digit, quality
            if seat == 2 and y > 0 and name in ("1m", "2m", "3m") and score < 0.72:
                # The top strokes of 二 and 三 can blend at the far edge.
                # Require the same isolated digit across three crop placements.
                digits = [
                    _check_man(
                        _orient(source, (x, y + j, w, h - j), -seat, shear, 0.06),
                        name,
                        score,
                        corroborated=True,
                    )
                    for j in (-1, 0, 1)
                ]
                if (
                    len({n for n, _ in digits}) == 1
                    and min(q for _, q in digits) >= 0.82
                    and sum(q >= 0.84 for _, q in digits) >= 2
                ):
                    name, score = min(digits, key=lambda pair: pair[1])
                elif h <= 21 and name in ("2m", "3m"):
                    name, score = _small_far_man(source, cut, shear) or (name, score)
        if seat and score < 0.54:
            name, score = _retry_river(
                source, cut, seat, shear, (1, 3) if sideways else (0,), name, score
            )
        if score < 0.65 and h <= 19:
            # A bevel at the very edge of a downscaled white dragon can
            # dominate a normalized crop. The entire interior must be blank.
            paper = face[9:-9, 9:-9]
            if paper.min() > 160 and 201 < paper.mean() < 235 and paper.std() < 6:
                name, score = "5z", 0.90
        if not sideways and score < 0.80 and not name.startswith("0"):
            reflected = lit_bonus(face, bonus, river=True)
            if reflected is None and seat == 2 and name.endswith("m"):
                reflected = _far_numeral(source, cut, shear, bonus)
            name, score = reflected or (name, score)
        if seat == 3 and not sideways and score < 0.54 and not name.startswith("0"):
            weak_left[tuple(box)] = face
        buckets[seat].append((rank, name, score, sideways, box))
    rivers, riichi = [], []
    for seat, rows in enumerate(buckets):
        rows.sort(key=lambda t: t[0])
        # Only the previous cell directly above the new discard can be
        # hidden by this pointer. Keep the response tile independent.
        if seat == 3 and len(rows) >= 2 and weak_left:
            rank, _, _, sideways, box = rows[-2]
            column, y = rank
            last_column, last_y = rows[-1][0]
            face = weak_left.get(tuple(box))
            if face is not None and column == last_column and 0.022 < last_y - y < 0.056:
                marked = _pointer_man(face)
                if marked:
                    rows[-2] = (rank, *marked, sideways, box)
        seq = [r[1] for r in rows]
        rivers.append(seq)
        riichi.append(any(r[3] for r in rows))
        low = tuple(i for i, r in enumerate(rows) if r[2] < 0.54)
        if len(low) > 4 or len(rows) > 24 or (rows and len(low) * 3 > len(rows) + 2):
            rivers[seat] = []
            riichi[seat] = False
            warnings.append(Issue("river", seat))
        elif low:
            warnings.append(Issue("river", seat, low))
    riichi_at = [
        next((j for j, r in enumerate(row) if r[3]), None) if riichi[i] else None
        for i, row in enumerate(buckets)
    ]
    return rivers, riichi, riichi_at, [[list(r[4]) for r in row] for row in buckets]


def recognize_frame(im, *, history=()):
    """Read an H×W×3 uint8 BGR frame without moving or editing it.

    The hand order, scores and [x, y, width, height] boxes are aligned.
    All positions are in pixels of the input frame. Scores are image-match
    measurements, not calibrated probabilities.
    """
    if (
        not isinstance(im, np.ndarray)
        or im.dtype != np.uint8
        or im.ndim != 3
        or im.shape[2] != 3
    ):
        raise ValueError("请提供三通道的 BGR 图像。")
    height, width = im.shape[:2]
    if (
        height < 350
        or width < 640
        or not 1.2 * height <= width <= 2.8 * height
        or height * width > 20_000_000
    ):
        raise ValueError("等待完整横向牌桌。")
    boxes = _boxes(im)
    hand_boxes, scale, top = _hand_boxes(im, boxes)
    warnings = []
    if len(boxes) > 350:
        raise ValueError("场景过于复杂。")
    dora = _dora(im, boxes, scale, top, warnings)
    bonuses = bonus_faces(dora)
    tiles = clear_glints(im, history, boxes, hand_boxes, scale, top)
    raw_hand = []
    for box in hand_boxes:
        face = _orient(tiles, box)
        name, score = red_glint(face) or _match(face)
        if score < 0.78:
            name, score = reflected_face(face) or (name, score)
        if score < 0.72:
            choices = [(name, score)] + [
                _match(_orient(tiles, box, pad=p)) for p in (0.022, 0.065, 0.094)
            ]
            best, best_score = max(choices, key=lambda c: c[1])
            if best_score > 0.73 and (name == best or sum(v == best for v, _ in choices) >= 2):
                name, score = best, best_score
        if score < 0.84 and not name.startswith("0"):
            name, score = lit_bonus(face, bonuses) or (name, score)
        raw_hand.append((name, score))
    if not raw_hand or sum(s > 0.56 for _, s in raw_hand) < max(1, len(raw_hand) / 2):
        raise ValueError("未辨认出有效手牌。")
    low = tuple(i for i, (_, s) in enumerate(raw_hand) if s < 0.66)
    if low:
        warnings.append(Issue("hand", 0, low))
    hand = [r[0] for r in raw_hand]
    concealed = []
    hidden = []
    meld_boxes = [[], [], [], []]
    groups = _melds(
        tiles,
        boxes,
        scale,
        top,
        hand_boxes,
        warnings,
        concealed,
        face_boxes=meld_boxes,
        opponent_ankan=hidden,
        history=history,
    )
    calls = [sum(g, []) for g in groups]
    size = len(hand) + 3 * len(groups[0])
    if size not in (13, 14):
        warnings.append(Issue("hand", 0))
    rivers, riichi, riichi_at, river_boxes = _rivers(
        tiles, boxes, scale, top, warnings, bonuses, history
    )
    visible = Counter(_normal(t) for t in hand + sum(calls, []) + sum(rivers, []) + dora)
    excess = [name for name, total in visible.items() if total > 4]
    if excess:
        warnings.append(Issue("count"))
    info = read_table_info(im, scale, top)
    choices, unclear = read_choices(im, boxes, hand_boxes, scale)
    return dict(
        **info,
        hand=_compact(hand),
        melds=[_compact(g) for g in groups[0]],
        concealedKan=concealed,
        rivers=[_compact(r) for r in rivers],
        calls=[_compact(c) for c in calls],
        callGroups=[[_compact(g) for g in row] for row in groups],
        opponentAnkan=[(who, _compact(g)) for who, g in hidden],
        riichi=riichi,
        riichiAt=riichi_at,
        dora=_compact(dora),
        warnings=warnings,
        boxes=[list(b) for b in hand_boxes],
        scores=[float(s) for _, s in raw_hand],
        enabled=tuple(bright_face(im, box) for box in hand_boxes),
        choices=choices,
        choice_uncertain=unclear,
        river_boxes=river_boxes,
        meld_boxes=meld_boxes,
        table_scale=scale,
        table_top=top,
    )
