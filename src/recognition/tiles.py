"""Tile candidates, geometric normalization and local face matching."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


def _normal(name):
    return name.replace("0", "5")


def paper_visible(im, box):
    """Reject pale, saturated background artwork enclosed by the brushwork."""
    x, y, w, h = box
    face = im[y : y + h : 2, x : x + w : 2]
    if not face.size:
        return False
    neutral = (np.ptp(face, axis=2) < 32) & (face.min(axis=2) >= 155)
    return bool(neutral.mean() >= 0.15)


def _signature(bgr):
    """Contrast, ink silhouette and color-channel evidence at a common size."""
    raw = bgr.astype(np.float32)
    gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
    paper_index = int(gray.size * 0.82)
    paper = float(np.partition(gray.ravel(), paper_index)[paper_index])
    if 85 < paper < 160:
        gain = 210.0 / paper
        raw *= gain
        gray *= gain
        paper = 210.0
    ink = np.clip((paper - gray - 23) / 101, 0, 1)
    red = np.clip((raw[..., 2] - raw[..., 1] - 34.0) / 74, 0, 1)
    green = np.clip((raw[..., 1] - raw[..., 2] - 18.0) / 65, 0, 1)
    y, x = np.where(ink > 0.38)
    if len(x) < 0.022 * gray.size:
        return None
    # Discard sparse border pixels without sorting the entire ink region.
    margin = round(0.007 * (len(x) - 1))
    offsets = (margin, len(x) - 1 - margin)
    y0, y1 = y[offsets[0]], y[offsets[1]]
    x.partition(offsets)
    x0, x1 = x[offsets[0]], x[offsets[1]]
    out = np.dstack((ink, 0.68 * red * ink, 0.68 * green * ink))
    out = out[y0 : y1 + 1, x0 : x1 + 1]
    out = cv2.resize(out, (48, 64), interpolation=cv2.INTER_LINEAR)
    out = cv2.GaussianBlur(out, (5, 5), 1.15)
    out -= 0.74 * np.float32(cv2.mean(out)[:3])
    return (out / max(1e-6, np.linalg.norm(out))).ravel()


@lru_cache(maxsize=5)
def _templates(resolution=None):
    ids, signatures = [], []
    folder = Path(__file__).parent / "templates"
    for path in sorted(folder.glob("??.png")):
        if path.stem == "5z":
            continue
        image = cv2.imdecode(np.frombuffer(path.read_bytes(), dtype=np.uint8), cv2.IMREAD_COLOR)
        face = image[16:125, 3:77].copy()
        face[:19, 57:] = 222  # eliminate the template rank label
        if resolution:
            # Match the blur caused by perspective correction on tiny faces.
            small = cv2.resize(face, resolution, interpolation=cv2.INTER_AREA)
            face = cv2.resize(small, (74, 74))
        ids.append(path.stem)
        signatures.append(_signature(face))
    if len(ids) != 36:
        raise ValueError("本地牌面模板缺失，请确认 recognition 文件夹完整。")
    return tuple(ids), np.stack(signatures)


def _match(tile, turns=(0,), *, resolution=None):
    ids, signatures = _templates(resolution)
    tile = np.rot90(tile, turns[0])
    vec = _signature(tile)
    if vec is None:
        return "5z", 0.96
    ranked = np.einsum("ij,j->i", signatures, vec)
    for r in turns[1:]:
        v = _signature(np.rot90(tile, r - turns[0]))
        if v is not None:
            ranked = np.maximum(ranked, np.einsum("ij,j->i", signatures, v))
    first, second = np.argsort(-ranked)[:2]
    # Small gaps, especially for 1/2/3 man, deserve extra attention.
    confidence = min(float(ranked[first]), 0.54 + 3 * float(ranked[first] - ranked[second]))
    name = ids[first]
    if name in ("0m", "5m") and len(turns) == 1:
        # A glint can erase the small red-five dot. Check the top numeral
        # itself, not the red 萬 below, which both faces have in common.
        half = tile[: tile.shape[0] // 2 - 3].astype(np.int16)
        red = half[:, :, 2] - half[:, :, 1]
        ink = half[:, :, 1] < 120
        if np.mean(ink & (red > 66)) > 0.055 and np.mean(ink & (red < 35)) < 0.018:
            name = "0m"
        elif (
            name == "0m" and np.mean(ink & (red < 24)) > 0.07 and np.mean(ink & (red > 52)) < 0.014
        ):
            name = "5m"
    return name, round(confidence, 3)


def _man_digit(face):
    """Isolate the black number above 萬, independent of the red character's size."""
    h, w = face.shape[:2]
    cut = face[: round(0.49 * h), round(0.095 * w) : round(0.905 * w)].astype(np.float32)
    green, red = cut[:, :, 1], cut[:, :, 2]
    # The red channel separates black brushstrokes from the red suit symbol.
    paper = float(np.partition(red.ravel(), int(0.8 * red.size))[int(0.8 * red.size)])
    ink = np.clip((paper - red - 20) / 116, 0, 1) * np.clip(1 - (red - green - 13) / 32, 0, 1)
    y, x = np.where(ink > 0.38)
    if len(x) < 0.033 * ink.size:
        return None
    margin = int(len(x) * 0.013)
    x.sort()
    glyph = ink[y[margin] : y[-1 - margin] + 1, x[margin] : x[-1 - margin] + 1]
    glyph = cv2.GaussianBlur(cv2.resize(glyph, (44, 27)), (5, 5), 1.05)
    glyph -= 0.8 * glyph.mean()
    return glyph.ravel() / max(1e-6, np.linalg.norm(glyph))


@lru_cache(maxsize=1)
def _man_references():
    folder = Path(__file__).parent / "templates"
    refs = []
    for rank in range(1, 10):
        buf = np.frombuffer((folder / f"{rank}m.png").read_bytes(), np.uint8)
        face = cv2.imdecode(buf, cv2.IMREAD_COLOR)[16:125, 3:77].copy()
        face[:19, 57:] = 222
        # A far-side tile may have only 15–25 rows of source pixels. Compare
        # against that level of blur as well as the original printed face.
        versions = [_man_digit(face)]
        for size in ((28, 22), (18, 15)):
            small = cv2.resize(face, size, interpolation=cv2.INTER_AREA)
            versions.append(_man_digit(cv2.resize(small, (74, 74))))
        refs.append(versions)
    return np.stack(refs)


def _man_evidence(face):
    """Return the best ordinary numeral, similarity and gap to the runner-up."""
    # Require a lower red 萬 and a black upper digit. In particular, never
    # replace a red five on the basis of a stray dark pixel in its top half.
    r = face[:, :, 2].astype(np.int16)
    red = r - face[:, :, 1] > 45
    mid = face.shape[0] // 2
    if red[mid:].mean() < 0.08 or red[: mid - 3].mean() > 0.045:
        return None
    digit = _man_digit(face)
    if digit is None:
        return None
    sims = np.einsum("ijk,k->ij", _man_references(), digit).max(axis=1)
    first, second = np.argsort(-sims)[:2]
    return f"{first+1}m", float(sims[first]), float(sims[first] - sims[second])


def _check_man(face, name, score, *, corroborated=False):
    """Read the upper numeral after rotating to the player's view."""
    if not name.endswith("m") or score >= 0.82:
        return name, score
    evidence = _man_evidence(face)
    if not evidence:
        return name, score
    label, quality, gap = evidence
    # Disagreeing with the full-face matcher requires a clearer margin.
    margin = 0.18 if label != name else 0.13
    # The caller must verify a unique legal set or consistent stroke readings
    # from three shifted crops. Never use this for concealed hand tiles.
    if corroborated and name != "0m" and quality >= 0.82:
        margin = 0.115
    if quality >= 0.70 and gap >= margin:
        return label, round(quality, 3)
    return name, score


def _check_bamboo(face, name, score):
    """A dark side bevel can make a thin two look like two columns of bamboo."""
    if score >= 0.74:
        return name, score
    b, g, r = cv2.split(face.astype(np.int16))
    if score < 0.54:
        # The 9 has green stalks on BOTH sides of a red central column
        # in every third. Tiny side tiles can otherwise look like red dots.
        stems = (g > r + 11) & (g > b + 4)
        red = (r > g + 26) & (r > b + 25)
        if all(0.05 < q.mean() < 0.22 for q in np.array_split(red, 3)) and all(
            q.mean() > 0.12 for q in np.array_split(stems, 3)
        ):
            cols = np.where(red)[1]
            left, right = np.percentile(cols, (2, 98))
            if (
                0.10 * face.shape[1] < right - left < 0.34 * face.shape[1]
                and 0.32 * face.shape[1] < (left + right) / 2 < 0.68 * face.shape[1]
                and min(stems[:, : int(left)].mean(), stems[:, int(right) + 1 :].mean()) > 0.12
            ):
                return "9s", 0.70
        if (
            name in ("2s", "4s", "2p")
            and not red.any()
            and all(q.mean() > 0.07 for q in np.array_split(stems, 4))
        ):
            left, right = np.percentile(np.where(stems)[1], (1, 99))
            if (
                0.11 * face.shape[1] < right - left < 0.35 * face.shape[1]
                and 0.12 * face.shape[1] < left < right < 0.88 * face.shape[1]
            ):
                if name == "2p":
                    # Tiny, blurred stalks can match dots. Require two dark
                    # green segments, a central break and two bamboo readings.
                    rows = (stems & (r < 160)).mean(axis=1)
                    middle = rows[round(0.40 * len(rows)) : round(0.61 * len(rows))]
                    if (
                        middle.min() > 0.03
                        or min(q.mean() for q in np.array_split(rows, 4)) < 0.08
                    ):
                        return name, score
                    low = [_match(face, resolution=size) for size in ((12, 20), (12, 24))]
                    if not all(n == "2s" and q >= 0.60 for n, q in low):
                        return name, score
                    return "2s", min(q for _, q in low)
                return "2s", 0.68
    if name not in ("2s", "4s"):
        return name, score
    green = (g - r > 15) & (g - b > 4) & (g < 210)
    if not 0.09 < green.mean() < 0.26 or min(t.mean() for t in np.array_split(green, 4)) < 0.07:
        return name, score
    # The two pips occupy one narrow column. Check width before cropping
    # so a real four or a partially clipped column cannot be reduced to two.
    x = np.nonzero(green)[1]
    left, right = np.percentile(x, (1, 99))
    width = face.shape[1]
    if not (0.13 * width < left < right < 0.86 * width and right - left < 0.34 * width):
        return name, score
    edge = round(0.13 * width)
    trimmed, q = _match(face[:, edge:-edge])
    ink, s = _match(np.where(green[:, :, None], face, 220).astype(np.uint8))
    if trimmed == ink == "2s" and min(q, s) > 0.50:
        if min(q, s) < 0.56:
            # Require both a narrow green stripe and agreement with two
            # independent low-resolution template sets, including all suits.
            low = [_match(face[:, edge:-edge], resolution=size) for size in ((12, 24), (14, 26))]
            if all(n == "2s" and value >= 0.68 for n, value in low):
                return "2s", min(value for _, value in low)
        if min(q, s) > score:
            return "2s", min(q, s)
    return name, score


def _boxes(im):
    blue, green, red = cv2.split(im)
    high = cv2.max(cv2.max(blue, green), red)
    low = cv2.min(cv2.min(blue, green), red)
    # Retain tiles selected by mouse over, which have a pink background.
    mask = cv2.bitwise_and(
        cv2.compare(low, 159, cv2.CMP_GE), cv2.compare(cv2.subtract(high, low), 64, cv2.CMP_LT)
    )
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=4)
    stats = stats[1:]
    stats = stats[stats[:, 4] > 0.000265 * im.shape[0] ** 2]
    boxes = [
        (int(x), int(y), int(w), int(h))
        for x, y, w, h, a in stats
        if min(w, h) >= 0.015 * im.shape[0] and a / (w * h) > 0.19
    ]
    # Disabled discards are darkened after calls. Adjacent illuminated cards
    # can also share a bevel on a resized window. Use independent brightness
    # bands, adding only full-sized candidates at a missing hand position.
    height, width = im.shape[:2]
    s = min(height, width * 9 / 16)
    start = int(height * 0.72)

    def plausible(t):
        x, y, a, b = t
        return (
            abs(x - width / 2) < 0.72 * s
            and 0.066 * s < a < 0.102 * s
            and 0.094 * s < b < 0.153 * s
            and y > start
            and 1.26 < b / a < 1.87
        )

    found = [box for box in boxes if plausible(box)]
    if len(found) < 14:
        lowband, highband = low[start:], high[start:]
        for band in (
            (lowband >= 102) & (highband < 167) & (highband - lowband < 24),
            (lowband >= 184) & (highband - lowband < 44),
            # At small sizes a large central pip can split a tile into
            # two parts. Close only vertical seams to preserve the gap
            # between neighboring faces.
            cv2.morphologyEx(
                ((lowband >= 140) & (highband - lowband < 77)).astype(np.uint8),
                cv2.MORPH_CLOSE,
                np.ones((max(5, int(s * 0.014)) | 1, 1), np.uint8),
                borderType=cv2.BORDER_CONSTANT,
                borderValue=0,
            ),
        ):
            _, _, cells, _ = cv2.connectedComponentsWithStats(
                band.astype(np.uint8), connectivity=4
            )
            for x, y, w, h, _ in cells[cells[:, 4] > 0.001 * s * s]:
                box = int(x), int(y + start), int(w), int(h)
                if plausible(box) and all(abs(x - b[0]) > 0.054 * s for b in found):
                    boxes.append(box)
                    found.append(box)
            if len(found) >= 14:
                break
    return boxes


def _orient(im, box, r=0, shear=0.0, pad=0.045):
    x, y, w, h = box
    x0, x1 = x + max(-shear * h, 0), x + w - max(shear * h, 0)
    q = np.float32([[x0, y], [x1, y], [x1 + shear * h, y + h], [x0 + shear * h, y + h]])
    dst = np.float32([[0, 0], [80, 0], [80, 80], [0, 80]])
    out = cv2.warpPerspective(
        im, cv2.getPerspectiveTransform(q, dst), (80, 80), borderMode=cv2.BORDER_REPLICATE
    )
    k = round(pad * 80)
    return np.rot90(out[k:-k, k:-k], r)
