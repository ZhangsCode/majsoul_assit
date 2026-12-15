"""Local OCR and image features for visible action buttons only."""

import base64
import os
import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
from core.contracts import ACTIONS
from core.lines import LineProcess
from PIL import Image, ImageDraw, ImageFont

from .menu import patterns, read_menu

ROOT = Path(__file__).resolve().parent
CN = str.maketrans("槓過榮栄鳴棄", "杠过荣荣鸣弃")


def normalize(mask):
    box = cv2.boundingRect(mask)
    x, y, w, h = box
    if w < 3 or h < 3:
        return None
    a = (
        cv2.resize(mask[y : y + h, x : x + w], (32, 32), interpolation=cv2.INTER_AREA).astype(
            np.float32
        )
        / 255
    )
    a = cv2.GaussianBlur(a, (5, 5), 1.28)
    a -= a.mean()
    return a.ravel() / max(np.linalg.norm(a), 1e-5)


@lru_cache(1)
def glyphs():
    vecs = []
    labels = []
    for face in [
        "msyhbd.ttc",
        "simkai.ttf",
        "STKAITI.TTF",
        "simhei.ttf",
        "msyh.ttc",
        "simsun.ttc",
    ]:
        try:
            font = ImageFont.truetype(str(Path(os.environ["WINDIR"]) / "Fonts" / face), 58)
        except OSError:
            continue
        for letter in "吃碰杠槓过過立直自摸榮荣和流局":
            im = Image.new("L", (92, 92), 0)
            ImageDraw.Draw(im).text((46, 46), letter, 255, font, anchor="mm")
            for kind in (False, True):
                a = np.array(im)
                if kind:
                    a = cv2.dilate(a, np.ones((3, 3), np.uint8))
                v = normalize(a)
                if v is not None:
                    vecs.append(v)
                    labels.append(letter.translate(CN))
    return labels, np.array(vecs)


def match_letters(part):
    """Additional high-threshold local templates for single characters missed by OCR."""
    names, templates = glyphs()
    if not names:
        return []
    b, g, r = cv2.split(part)
    gray = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)
    result = []
    for mask in [
        ((g > 157) & (r > 174)).astype(np.uint8) * 255,
        (gray < 70).astype(np.uint8) * 255,
    ]:
        boxes = cv2.findContours(
            cv2.dilate(mask, np.ones((5, 5), np.uint8)), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE
        )[0]
        for box in boxes:
            x, y, w, h = cv2.boundingRect(box)
            if not 20 <= h <= 107 or not 0.63 < w / h < 1.35:
                continue
            v = normalize(mask[y : y + h, x : x + w])
            if v is None:
                continue
            scores = np.einsum("ij,j->i", templates, v)
            idx = int(scores.argmax())
            if (
                scores[idx] > 0.78
                and scores[idx]
                - max((s for i, s in enumerate(scores) if names[i] != names[idx]), default=0)
                > 0.05
            ):
                result.append(dict(text=names[idx], x=x, y=y, w=w, h=h))
    return result


def decode_labels(words):
    units = []
    for item in words:
        s = re.sub(r"\s+", "", item["text"]).translate(CN)
        if not s or len(s) > 8 or item["h"] < 18 or item["h"] > 110:
            continue
        w = item["w"] / len(s)
        if not 0.35 < w / item["h"] < 1.72:
            continue
        for j, c in enumerate(s):
            if c in "吃碰杠过立直自摸荣和流局":
                units.append(
                    (c, item["x"] + (j + 0.5) * w, item["y"] + 0.5 * item["h"], item["h"])
                )
    out = {}
    for c, x, y, h in units:
        if c in "吃碰杠过":
            out.setdefault(c, (x, y, h))
        if c not in "立自荣流":
            continue
        for char, xx, yy, hh in units:
            if (
                c + char in ACTIONS
                and 0.28 * h < xx - x < 1.85 * max(h, hh)
                and abs(y - yy) < 0.45 * max(h, hh)
            ):
                out.setdefault(c + char, ((x + xx) / 2, (y + yy) / 2, max(h, hh)))
    return out


def button_matches(gray):
    # The local client uses brush lettering, which can be missed by text OCR.
    a = cv2.resize(gray, None, fx=0.46, fy=0.46, interpolation=cv2.INTER_AREA)
    out = {}
    for name, q in patterns().items():
        best = 0.53
        for z in (1, 0.92, 1.09, 0.84, 1.18):
            p = cv2.resize(q, None, fx=z, fy=z)
            if p.shape[0] > a.shape[0] or p.shape[1] > a.shape[1]:
                continue
            _, v, _, loc = cv2.minMaxLoc(cv2.matchTemplate(a, p, cv2.TM_CCOEFF_NORMED))
            if v > best:
                best = v
                out[name] = (
                    v,
                    (
                        (loc[0] + p.shape[1] * 0.5) / 0.46,
                        (loc[1] + p.shape[0] * 0.5) / 0.46,
                        p.shape[0] / 0.46,
                    ),
                )
    return out


def known_buttons(gray):
    return {k: box for k, (score, box) in button_matches(gray).items() if score >= 0.655}


def _discard_badge(part, box):
    """An isolated gold discard label over our mint arrow is not a ron plaque."""
    x, y, _ = map(round, box)
    if x < 75 or y < 30 or x + 75 > part.shape[1] or y + 53 > part.shape[0]:
        return False
    b, g, r = cv2.split(part[y - 30 : y + 53, x - 75 : x + 75].astype(np.int16))
    gold = (abs(r - 255) < 10) & (abs(g - 207) < 10) & (abs(b - 93) < 10)
    mint = (abs(r - 108) < 12) & (abs(g - 255) < 12) & (abs(b - 211) < 12)
    if gold.sum() < 520 or mint.sum() < 20:
        return False
    gy, gx = np.where(gold)
    my, mx = np.where(mint)
    return bool(
        37 < np.ptp(gx) < 82
        and 20 < np.ptp(gy) < 46
        and abs(np.median(gx) - 75) < 13
        and abs(np.median(gy) - 30) < 12
        and abs(np.median(mx) - np.median(gx)) < 5
        and 0 < my.min() - gy.max() < 15
        and np.ptp(mx) < 29
        and np.ptp(my) < 23
        and np.mean((r > g + 35) & (r > b + 38) & (g < 144)) < 0.016
    )


def _click_blossom(part, box):
    """Reject a weak ron-glyph lookalike only when the pink cursor effect is isolated."""
    x, y, h = (round(v) for v in box)
    area = part[max(0, y - h) : y + h, max(0, x - 128) : x + 128]
    if not area.size:
        return False
    b, g, r = cv2.split(area.astype(np.int16))
    pink = (r > 161) & (r > g + 31) & (b > g + 20) & (b > 126) & (r > b - 9)
    # A genuine plaque has a spread of red backing behind the light strokes.
    red = (r > 72) & (r > g + 36) & (r > b + 38) & (g < 144)
    cx, cy = x - max(0, x - 128), y - max(0, y - h)
    wings = np.abs(np.arange(area.shape[1]) - cx) >= 63
    if wings.sum() < 90 or red[:, wings].mean() > 0.015 or np.count_nonzero(pink) < 480:
        return False
    yy, xx = np.where(pink)
    return bool(
        abs(float(np.median(xx)) - cx) < 21
        and abs(float(np.median(yy)) - cy) < 21
        and 32 < np.ptp(xx) < 125
        and 32 < np.ptp(yy) < 125
    )


class Buttons:
    def __init__(self):
        self.ocr = LineProcess([str(ROOT / "ocr" / "LocalOcr.exe")], cwd=ROOT)
        self.mode = "中文识别"
        self.verified = frozenset()
        self.uncertain = False

    def close(self):
        self.ocr.stop()

    def locate(self, im, boxes):
        self.verified = frozenset()
        self.uncertain = False
        h, w = im.shape[:2]
        s = (w * 0.5 - boxes[0][0]) / 0.682
        edge = int(np.median([y for x, y, a, b in boxes]))
        # Keep the OCR rectangle clear of the hand, side toolbar and opposing rivers.
        x0 = max(0, round(w * 0.5 - s * 0.57))
        x1 = min(w, round(w * 0.5 + s * 0.83))
        y0 = max(0, int(edge - 0.30 * s))
        y1 = min(h, edge - int(0.004 * s))
        if x1 <= x0 or y1 <= y0:
            self.uncertain = True
            return {}
        f = 980 / s
        part = cv2.resize(im[y0:y1, x0:x1], None, fx=f, fy=f, interpolation=cv2.INTER_LINEAR)
        # OCR sees only this small crop, never the whole screen.
        gray = cv2.cvtColor(part, cv2.COLOR_BGR2GRAY)
        menu = read_menu(part, gray)
        if menu is not None:
            labels, self.verified, self.uncertain = menu
            self.mode = "按钮网格"
            return {
                k: (round(x0 + x / f), round(y0 + y / f), round(t / f))
                for k, (x, y, t) in labels.items()
            }
        # A compact fallback also handles isolated win buttons. Keep the
        # upper strip, where an opponent's river can encroach, out of OCR.
        skip = max(0, gray.shape[0] - 226)
        gray, part = gray[skip:], part[skip:]
        y0 += skip / f
        _, light = cv2.threshold(gray, 155, 255, cv2.THRESH_BINARY_INV)
        canvas = np.vstack((gray, np.full((20, gray.shape[1]), 255, np.uint8), light))
        hits = match_letters(part)
        try:
            payload = base64.b64encode(
                cv2.imencode(".png", canvas, [cv2.IMWRITE_PNG_COMPRESSION, 1])[1]
            )
            run = self.ocr.send(payload)
            if "error" in run:
                raise RuntimeError()
            self.mode = "中文识别"
            for i in run["words"]:
                if i["y"] >= gray.shape[0] + 20:
                    i["y"] -= gray.shape[0] + 20
                hits.append(i)
        except Exception:
            self.mode = "字形匹配"
        labels = decode_labels(hits)
        matches = button_matches(gray)
        verified = set()
        for k, (score, box) in matches.items():
            optical = labels.get(k)
            corroborated = (
                optical and abs(optical[0] - box[0]) < 35 and abs(optical[1] - box[1]) < 30
            )
            if score >= 0.655:
                labels[k] = box
            # Stricter than display. OCR alone must never turn arbitrary
            # text on the table into a click. Require spatial agreement.
            if score >= 0.755 or (score >= 0.615 and corroborated):
                verified.add(k)
            elif score >= 0.56 and not (
                k == "荣和"
                and score < 0.655
                and not optical
                and (_click_blossom(part, box) or _discard_badge(part, box))
            ):
                self.uncertain = True
        self.verified = frozenset(verified)
        self.uncertain |= set(labels) != verified
        return {
            k: (round(x0 + x / f), round(y0 + y / f), round(t / f))
            for k, (x, y, t) in labels.items()
        }
