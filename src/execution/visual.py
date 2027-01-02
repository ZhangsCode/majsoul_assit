"""Compare the actual live pixels with the analysis immediately before dispatch."""

from statistics import median

import cv2
import numpy as np

from core.contracts import bonus_faces, unpack
from recognition.settlement import read_layer

from .guards import tenpai


def turn_timer(frame):
    """Binary shape of the large amber overtime digits, not the white +time display."""
    h, w = frame.shape[:2]
    s = min(h, w * 9 / 16)
    cx, cy = round(w / 2 + 0.495 * s), round(h / 2 + 0.257 * s)
    dx, dy = round(0.073 * s), round(0.049 * s)
    patch = frame[cy - dy : cy + dy, cx - dx : cx + dx]
    if patch.size == 0:
        return None
    blue, green, red = cv2.split(
        cv2.resize(patch, (64, 40), interpolation=cv2.INTER_AREA).astype(np.int16)
    )
    ink = (red > 214) & (green > 124) & (red - green > 12) & (green - blue > 50)
    if not (0.08 < ink.mean() < 0.52 and ink[4:11].mean() > 0.07 and ink[27:34].mean() > 0.07):
        return None
    if ink[0:1].mean() > 0.08 or ink[-1:].mean() > 0.08:
        return None
    if np.mean(green[4:11][ink[4:11]]) - np.mean(green[27:34][ink[27:34]]) < 18:
        return None
    return int.from_bytes(np.packbits(ink).tobytes(), "big")


def _red_ink(tile):
    # Subtract the paper tint. A hovered normal five may turn pink but
    # must retain its dark strokes, unlike a red five with the same shape.
    g = tile[:, :, 1].astype(np.int16)
    tint = tile[:, :, 2].astype(np.int16) - g
    paper = g > int(g.max()) - 26
    return np.mean(tint > np.median(tint[paper]) + 44)


def _same_centered_pip(a, b, first, second):
    """A glint may shift across the same central red pip before a button press."""
    h, w = first.shape
    y, x = np.indices((h, w))
    center = (x / w - 0.5) ** 2 + (1.5 * (y / h - 0.56)) ** 2 < 0.33**2
    for mask in (first, second):
        if not 0.18 < mask[center].mean() < 0.55 or mask[~center].mean() > 0.006:
            return False
    if np.count_nonzero(first & second) < 0.54 * np.count_nonzero(first | second):
        return False
    glint = False
    edges = []
    for face in (a, b):
        bright = face.min(axis=2) > 235
        if bright.mean() > 0.01:
            lo, hi = np.percentile((x + 0.46 * y)[bright], (2, 98))
            if hi - lo > 0.62 * w:
                return False
            glint = True
        gray = cv2.cvtColor(face, cv2.COLOR_BGR2GRAY).astype(np.float32)
        detail = (gray - cv2.GaussianBlur(gray, (0, 0), max(1, 0.043 * w)))[~center]
        if np.std(detail) < 13:
            return False
        edges.append(detail / np.linalg.norm(detail))
    return glint and float(edges[0] @ edges[1]) > 0.79


def _same_red_glint(before, current, box, *, red_five=False):
    """Only allow a diagonal reflection on the same stationary non-target red tile."""
    x, y, w, h = box
    u, v = max(1, w // 10), max(1, h // 10)
    a, b = [pic[y + v : y + h - v, x + u : x + w - u] for pic in (before, current)]
    if not a.size or a.shape != b.shape:
        return False

    def red(tile):
        blue, green, r = cv2.split(tile.astype(np.int16))
        return r - np.maximum(blue, green) > 32

    first, second = red(a), red(b)
    if min(first.mean(), second.mean()) < 0.10:
        return _same_centered_pip(a, b, first, second)
    if np.count_nonzero(first & second) < 0.75 * np.count_nonzero(first | second):
        return False
    # The white band travels across the same face. Out-of-band pixels must
    # agree, including the shade of the paper in the riichi selection state.
    yy, xx = np.indices(a.shape[:2])
    diagonal = xx + 0.46 * yy
    excluded = np.zeros_like(first)
    for tile in (a, b):
        bright = tile.min(axis=2) > 235
        if np.mean(bright) < 0.003:
            continue
        lo, hi = np.percentile(diagonal[bright], [2, 98])
        if hi - lo > 0.49 * w:
            return False
        excluded |= (diagonal >= lo - 0.13 * w) & (diagonal <= hi + 0.13 * w)
    if not excluded.any():
        return False
    if np.mean(excluded) > 0.64:
        # The safety margin around a central glint can hide too many pips.
        # Require matching red ink above AND matching detail under the band.
        return (
            red_five and _shared_strokes(a, b, 0.90) and _moving_light(before, current, box, 0)
        )
    delta = cv2.absdiff(a, b).max(axis=2)
    return bool(np.mean(delta[~excluded] > 18) < 0.02)


def _piece(before, current, box, slide=0, bright=False, limit=0.84, colors=None):
    """Allow vertical hover travel, but never search left or right for a substitute."""
    x, y, w, h = box
    u, v = max(1, w // 10), max(1, h // 10)
    x, y, w, h = x + u, y + v, w - 2 * u, h - 2 * v
    if min(h, w) < 6 or x < 0 or y < 0 or x + w > before.shape[1] or y + h > before.shape[0]:
        return False
    patch = before[y : y + h, x : x + w]
    check = current[y : y + h, x : x + w]
    if colors is not None:
        prior, live = colors
        if not np.array_equal(prior[y : y + h, x : x + w], live[y : y + h, x : x + w]):
            # Verify color at the best vertical alignment too. Two different
            # physical fives can differ by less than 5 gray levels on average.
            offset = 0
            if slide and np.std(patch) > 6:
                y0 = max(0, y - slide)
                search = current[y0 : y + h + slide, x : x + w]
                offset = (
                    y0
                    + cv2.minMaxLoc(cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED))[3][
                        1
                    ]
                    - y
                )
            a = _red_ink(prior[y : y + h, x : x + w])
            b = _red_ink(live[y + offset : y + h + offset, x : x + w])
            if abs(a - b) > 0.042:
                return False
    if np.mean(cv2.absdiff(patch, check)) <= 6 and (not bright or np.mean(check >= 159) > 0.26):
        return True
    y0 = max(0, y - slide)
    search = current[y0 : y + h + slide, x : x + w]
    if np.std(patch) < 6:
        # White dragon has little texture. A replacement with printed pips,
        # a dimmed back or an overlay cannot pass this near-flat comparison.
        baseline = float(patch.mean())
        if abs(float(check.mean()) - baseline) < 28 and np.std(check) < 11:
            return True
        if not slide or baseline < 165:
            return False
        # Only allow a vertical translation. Do not accept a blank area
        # somewhere else or any new ink in the interior of the face.
        distance = cv2.matchTemplate(search, patch, cv2.TM_SQDIFF)
        _, _, (_, dy), _ = cv2.minMaxLoc(distance)
        aligned = search[dy : dy + h]
        return bool(
            abs(float(aligned.mean()) - baseline) < 23
            and np.std(aligned) < 9
            and np.mean(aligned < 140) < 0.007
        )
    corr = cv2.matchTemplate(search, patch, cv2.TM_CCOEFF_NORMED)
    _, score, _, (_, offset) = cv2.minMaxLoc(corr)
    if score < limit:
        return False
    if bright:
        selected = search[offset : offset + h]
        return bool(np.mean(selected >= 159) > 0.26)
    return True


def _glare_mask(patch):
    # A sweep loses detail only in a narrow diagonal band. Never treat a
    # uniform white obstruction or a brightened whole tile as a reflection.
    bright = patch.min(2) > 236
    if bright.mean() < 0.006:
        return np.zeros_like(bright)
    y, x = np.indices(bright.shape)
    axis = x + 0.46 * y
    low, high = np.percentile(axis[bright], (0.5, 99.5))
    if high - low > 0.63 * patch.shape[1] or bright.mean() > 0.51:
        return None
    return (axis >= low - 2) & (axis <= high + 2)


def _shared_strokes(a, b, minimum=0.82):
    """Two glints can cover different strokes. Compare local ink contrast across both."""
    edges = []
    for tile in (a, b):
        shade = tile.min(2).astype(np.float32)
        if (shade < 115).mean() < 0.055 or (shade > 159).mean() < 0.30:
            return False
        blurred = cv2.GaussianBlur(shade, (0, 0), max(0.9, 0.035 * shade.shape[1]))
        ink = np.maximum(blurred - shade, 0)
        edges.append(ink / max(float(np.linalg.norm(ink)), 1e-6))
    return float(np.sum(edges[0] * edges[1])) >= minimum


def _normal_five(before, current, box, tile):
    """Prove colored corners and a red center on both stationary ordinary fives."""
    x, y, w, h = box
    u, v = max(1, w // 10), max(1, h // 10)
    a, b = [pic[y + v : y + h - v, x + u : x + w - u] for pic in (before, current)]
    for face in (a, b):
        direct = face.astype(np.int16)
        blue, green, red = cv2.split(direct)
        center = red - np.maximum(blue, green) > 32
        if tile == "5p":
            # A diagonal beam can brighten two corner pips almost completely.
            # Both must still be achromatic, with black ink on the other diagonal.
            chroma = np.ptp(direct, axis=2)
            black = (direct.max(2) < 115) & (chroma < 24)
            h0, w0 = face.shape[:2]
            central = np.s_[h0 // 3 : 2 * h0 // 3, w0 // 3 : 2 * w0 // 3]
            if center[central].mean() < 0.14:
                return False
            for row in (slice(0, h0 // 3), slice(-h0 // 3, None)):
                for col in (slice(0, w0 // 3), slice(-w0 // 3, None)):
                    if center[row, col].mean() > 0.02 or (chroma[row, col] > 36).mean() > 0.06:
                        return False
            if (
                black[: h0 // 3, : w0 // 3].mean() < 0.12
                or black[-h0 // 3 :, -w0 // 3 :].mean() < 0.12
            ):
                return False
            continue
        bamboo = green - np.maximum(blue, red) > 26
        d = face.shape[1] // 3
        if center[:, d:-d].mean() < 0.08 or bamboo[:, d:-d].mean() > 0.03:
            return False
        for edge in (slice(None, d), slice(-d, None)):
            if center[:, edge].mean() > 0.01:
                return False
            if any(part.mean() < 0.12 for part in np.array_split(bamboo[:, edge], 2)):
                return False
    return _shared_strokes(a, b, 0.90) and _moving_light(before, current, box, 0)


def _shaded_glint(before, current, box):
    """Only a moving diagonal light may differ on a disabled, darkened dora."""
    x, y, w, h = box
    u, v = w // 10, h // 10
    a, b = [
        pic[y + v : y + h - v, x + u : x + w - u].astype(np.int16) for pic in (before, current)
    ]
    if not a.size or a.shape != b.shape:
        return False
    for img in (a, b):
        shade = img.min(2)
        if (shade < 70).mean() < 0.12 or ((shade >= 123) & (shade <= 142)).mean() < 0.14:
            return False
    # The client adds almost the same intensity to all channels. A colored
    # overlay or a freshly enabled tile cannot be explained by this profile.
    diff = a - b
    if np.ptp(diff, axis=2).max() > 6:
        return False
    delta = diff.mean(2)
    unchanged = np.abs(delta) < 5
    if unchanged.mean() < 0.55 or np.max(np.abs(delta)) < 76:
        return False
    yy, xx = np.indices(delta.shape)
    bins = np.rint(xx + 0.53 * yy).astype(int)
    profile = np.bincount(bins.ravel(), delta.ravel()) / np.maximum(1, np.bincount(bins.ravel()))
    residual = np.abs(delta - profile[bins])
    if np.max(residual) > 42 or np.std(residual) > 8:
        return False
    # A new printed stroke within the band still changes the fine edges.
    edges = []
    for img in (a, b):
        gray = img.min(2).astype(np.float32)
        detail = gray - cv2.GaussianBlur(gray, (0, 0), max(0.9, 0.035 * gray.shape[1]))
        edges.append(detail / max(float(np.linalg.norm(detail)), 1e-6))
    return float(np.sum(edges[0] * edges[1])) >= 0.95


def _moving_light(before, current, box, slide, *, passing=False):
    """Confirm stationary artwork under moving light, optionally lifted in its own column."""
    x, y, w, h = box
    u, v = max(1, w // 10), max(1, h // 10)
    a = before[y + v : y + h - v, x + u : x + w - u]
    first = _glare_mask(a)
    if first is None:
        return False
    offsets = [0]
    if slide:
        top = max(0, y + v - slide)
        patch = current[top : y + h - v + slide, x + u : x + w - u]
        offset = (
            cv2.minMaxLoc(cv2.matchTemplate(patch, a, cv2.TM_CCOEFF_NORMED))[3][1] + top - y - v
        )
        offsets.extend([offset, round(-0.82 * slide)])
    for dy in set(offsets):
        b = current[y + v + dy : y + h - v + dy, x + u : x + w - u]
        if b.shape != a.shape:
            continue
        second = _glare_mask(b)
        if second is None or not (first.any() or second.any()):
            continue
        shared = ~(first | second)
        coverage = shared.mean()
        if coverage < 0.12:
            continue
        shade = b.min(2)[shared]
        if (shade > 159).mean() < 0.30:
            continue
        # If only a blank corner is shared, both images must independently
        # retain enough ink to verify the same fine detail under the glints.
        if coverage < 0.34 or (shade < 115).mean() < 0.055:
            # A single broad glint can hide most ink on a thin bamboo tile.
            # Only for a stationary, unrelated tile while passing, require a
            # larger shared area and a strong match of the entire ink pattern.
            if first.any() and second.any():
                if not _shared_strokes(a, b):
                    continue
            elif not (
                passing and not slide and coverage >= 0.34 and _shared_strokes(a, b, 0.90)
            ):
                continue
        # Scaling a raised tile can move the strokes by half a pixel.
        # Accept a vertical sample from an adjacent row only at the expected
        # lift, after separately matching the printed edges. Never move across columns.
        if slide and w < 80 and abs(dy + 0.82 * slide) < 1.5 and _shared_strokes(a, b, 0.78):
            vertical = np.ones((3, 1), np.uint8)
            darker = cv2.subtract(cv2.erode(a, vertical), b).max(2)
            lighter = cv2.subtract(cv2.erode(b, vertical), a).max(2)
        else:
            darker = cv2.subtract(a, b).max(2)
            lighter = cv2.subtract(b, a).max(2)
        delta = np.maximum(darker, lighter)
        if delta[shared].mean() > 4 or (delta[shared] > 24).mean() > 0.018:
            continue
        # A glint only adds light. Reject new ink in its path even when
        # most of the diagonal itself was excluded from the comparison.
        if np.mean((darker > 34) & ~first) > 0.007 or np.mean((lighter > 34) & ~second) > 0.007:
            continue
        return True
    return False


def _wait_preview(old, new, step, low, scale):
    """Recognize a compact wait preview only after a real lift into tenpai."""
    if (
        step.confirm
        or step.move.before.actions
        or not tenpai(step.move.rest, step.move.before.melds)
    ):
        return False
    x, y, w, h = step.box
    # A raised printed face must match the exact old column. A featureless
    # tile cannot prove a lift this way, so require the normal pixel check.
    face = old[y + h // 6 : y + 5 * h // 6, x + w // 7 : x + 6 * w // 7]
    start = y + h // 6 - round(0.055 * scale)
    strip = new[start : y + 5 * h // 6, x + w // 7 : x + 6 * w // 7]
    if start < 0 or not face.size or np.std(face) < 8:
        return False
    _, score, _, (_, offset) = cv2.minMaxLoc(
        cv2.matchTemplate(strip, face, cv2.TM_CCOEFF_NORMED)
    )
    rise = y + h // 6 - start - offset
    if score < 0.90 or not 0.20 * h < rise < 0.43 * h:
        return False
    # Look beyond the diff strip to see the whole miniature row. Reject
    # full-size choices, bright text outside the row and unrelated changes.
    center = new.shape[1] / 2
    region = (
        slice(round(low - 0.335 * scale), round(low - 0.18 * scale)),
        slice(round(center - 0.40 * scale), round(center + 0.416 * scale)),
    )
    before, after = old[region], new[region]
    delta = cv2.absdiff(before, after) > 42
    bright = (after > 157) & delta
    components = cv2.connectedComponentsWithStats(bright.astype(np.uint8))[2][1:]
    mini = []
    for u, v, a, b, area in components:
        if (
            0.025 * scale <= a < 0.059 * scale
            and 0.042 * scale <= b < 0.084 * scale
            and 1.18 < b / a < 1.93
            and area > 0.42 * a * b
        ):
            mini.append((u, v, a, b))
        elif area > 0.00075 * scale**2 or a > 0.074 * scale or b > 0.092 * scale:
            return False
    if not 1 <= len(mini) <= 6:
        return False
    mini.sort()
    left, top, width, height = mini[0]
    if any(
        abs(v - top) > 0.009 * scale
        or abs(a - width) > 0.009 * scale
        or abs(b - height) > 0.010 * scale
        for u, v, a, b in mini
    ):
        return False
    if any(not width <= q[0] - p[0] <= 0.115 * scale for p, q in zip(mini, mini[1:])):
        return False
    u0, u1 = max(0, left - round(0.11 * scale)), mini[-1][0] + width + round(0.13 * scale)
    if delta[:, :u0].sum() + delta[:, u1:].sum() > 0.00065 * scale**2:
        return False
    # Small paper faces have a dark backing on both sides. A lone digit,
    # an action plaque, or a white obstruction cannot stand in for the tray.
    pad = round(0.009 * scale)
    for u, v, a, b in mini:
        if u < pad or u + a + pad > after.shape[1]:
            return False
        if any(np.mean(after[v : v + b, k : k + pad] < 72) < 0.69 for k in (u - pad, u + a)):
            return False
    return np.mean(after[delta] < 72) > 0.42


def matches(reference, current, layout, step, *, hover=False, why=None, changed=None):
    """Optionally report the first rejection and its changed hand box to the caller."""
    def reject(reason):
        if why is not None:
            why.append(reason)
        return False

    if (
        current is None
        or reference is None
        or reference.shape != current.shape
        or len(reference.shape) != 3
        or reference.shape[2] != 3
    ):
        return reject("没有同尺寸复核画面")
    h, w = current.shape[:2]
    layer, blocked = read_layer(current)
    if step.kind == "settlement":
        return (not blocked and step.matches(layer, h)) or reject("页面或弹窗已变化")
    if blocked or layer:
        return reject("弹窗遮挡牌桌")
    s = min(h, w * 9 / 16)
    old = cv2.cvtColor(reference, cv2.COLOR_BGR2GRAY)
    new = cv2.cvtColor(current, cv2.COLOR_BGR2GRAY)
    low = median(y + bh for x, y, bw, bh in layout.boxes)
    # The scoreboard catches modal layers and page changes outside a tile.
    center = (
        round(0.5 * w - 0.105 * s),
        round(low - 0.69 * s),
        round(0.21 * s),
        round(0.117 * s),
    )
    if not _piece(old, new, center, limit=0.78):
        return reject("中央计分盘有变化")
    board = step.move.before
    # Passing a call or declining a declaration can coincide with a glint on
    # an unrelated dora. A planned follow-up discard still needs its own check.
    passing = (
        step.kind == "button"
        and step.label == "过"
        and step.move.action in ("过", "打")
        and not any(w.kind in ("count", "dora") for w in board.warnings)
    )
    tiles = unpack(board.hand) if step.kind == "hand" or passing else []
    bonus = bonus_faces(unpack(board.dora)) if tiles else set()
    for i, b in enumerate(layout.boxes):
        chosen = i == step.index and step.kind == "hand"
        if not _piece(
            old,
            new,
            b,
            round(0.055 * s) if hover else 0,
            chosen,
            0.86 if chosen else 0.80,
            (reference, current),
        ):
            unrelated = i < len(tiles) and i not in step.move.indices and not chosen
            if not chosen and _same_red_glint(
                reference, current, b, red_five=unrelated and tiles[i][0] == "0"
            ):
                continue
            if (
                unrelated
                and step.kind == "hand"
                and not step.confirm
                and not board.actions
                and not board.warnings
                and len(layout.enabled) == len(tiles)
                and not layout.enabled[i]
                and layout.enabled[step.index]
                and tiles[i] in bonus
                and tiles[i][0] not in "05"
                and _shaded_glint(reference, current, b)
            ):
                continue
            if (
                unrelated
                and tiles[i] in ("5s", "5p")
                and tiles[i] in bonus
                and not any(w.kind in ("count", "dora") for w in board.warnings)
                and _normal_five(reference, current, b, tiles[i])
            ):
                continue
            if (
                i < len(tiles)
                and (not passing or i not in step.move.indices)
                and tiles[i] in bonus
                and tiles[i][0] not in "05"
                and _moving_light(
                    reference,
                    current,
                    b,
                    round(0.055 * s) if hover and chosen else 0,
                    passing=passing,
                )
            ):
                continue
            if changed is not None:
                changed.append(b)
            return reject(f"第 {i+1} 张手牌有变化")
    if step.kind == "hand":
        # A menu can appear between recognition and dispatch. Exclude the
        # strip directly above the tiles where our training arrows are drawn.
        a = slice(round(low - 0.293 * s), round(low - 0.206 * s))
        b = slice(round(0.5 * w - 0.365 * s), round(0.5 * w + 0.416 * s))
        diff = cv2.absdiff(old[a, b], new[a, b])
        if not diff.size:
            return reject("未找到操作区")
        if np.mean(diff > 42) > 0.039 and not (hover and _wait_preview(old, new, step, low, s)):
            return reject("手牌上方操作区有变化")
    elif step.kind == "button":
        if not _piece(
            old, new, step.box, round(0.01 * s) if hover else 0, limit=0.76 if hover else 0.88
        ):
            return reject("目标按钮有变化")
        for k, (x, y, t) in layout.marks.items():
            if k == step.label:
                continue
            d = round(0.38 * t)
            if not _piece(old, new, (x - d, y - d, 2 * d, 2 * d), limit=0.77):
                return reject(f"其他按钮「{k}」有变化")
        # A new action can appear above the old ones during a staggered
        # animation. Do not execute the previous plan before reading it.
        if "过" in layout.marks:
            x, y, _ = layout.marks["过"]
            for col, row in ((0, 1), (1, 1)):
                cx, cy = round(x - col * 0.267 * s), round(y - row * 0.12 * s)
                if any(
                    abs(cx - u) < 0.06 * s and abs(cy - v) < 0.05 * s
                    for u, v, _ in layout.marks.values()
                ):
                    continue
                dx, dy = round(0.074 * s), round(0.032 * s)
                diff = cv2.absdiff(
                    old[cy - dy : cy + dy, cx - dx : cx + dx],
                    new[cy - dy : cy + dy, cx - dx : cx + dx],
                )
                if not diff.size or np.mean(diff > 42) > 0.075:
                    return reject("上排按钮区有变化")
    elif step.kind == "choice":
        if not all(
            _piece(
                old, new, b, round(0.016 * s) if hover else 0, True, colors=(reference, current)
            )
            for group in layout.choices
            for b in group.boxes
        ):
            return reject("鸣牌组合有变化")
    else:
        return reject("未知操作类型")
    return True
