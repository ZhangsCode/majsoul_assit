"""Offline, multi-frame behavior. Only the test widget can receive clicks."""

from dataclasses import replace
from itertools import product
import cv2
import numpy as np

from core.contracts import unpack
from data import DATA, frame, read as load_image, resize
from desktop.autoplay import Autoplay
from execution.guards import FACES
from execution.planner import Planner
from execution.visual import matches
from presentation.text import view_data
from recognition.table import recognize_frame
from replay import render
from test_autoplay import LocalPad, TestPointer
from test_execution import position, read
from test_recognition import board, tile


def choose(f, pairs):
    f = f.copy()
    f[645:845, 395:1565] = [91, 60, 39]
    x = 960 - (sum(len(g) for g in pairs) * 85 + 32 * (len(pairs) - 1)) // 2
    for g in pairs:
        for t in g:
            p = tile(t)
            p[16:36, 60:78] = 222
            f[681:800, x : x + 82] = cv2.resize(p[15:127, 2:78], (82, 119))
            x += 85
        x += 32
    return f


def play(f):
    f = f.copy()
    f[665:845, 855:1575] = [91, 60, 39]
    return f


def restrict(f, choice):
    f = play(f)
    t = recognize_frame(f)
    for i, (x, y, w, h) in enumerate(t["boxes"]):
        if i != choice:
            f[y : y + h, x : x + w] = np.uint8(f[y : y + h, x : x + w] * 0.57)
    return f


def after_call(original):
    f = original
    t = recognize_frame(f)
    b = t["boxes"]
    f = play(f)
    f[854:, :] = [91, 60, 39]
    for i, ((x, y, w, h), src) in enumerate(zip(b, b[2:])):
        ox, oy, ow, oh = src
        f[y : y + h, x : x + w] = cv2.resize(original[oy : oy + oh, ox : ox + ow], (w, h))
    x = 1756
    for j, t in enumerate(["4m", "3m", "2m"]):
        p = tile(t)
        p[16:36, 60:78] = 222
        a, hh = (76, 50) if j == 0 else (62, 68)
        x -= a + 3
        y = 902 if j == 0 else 885
        f[y : y + hh, x : x + a] = cv2.resize(np.rot90(p[15:127, 2:78], int(j == 0)), (a, hh))
    return f


def move(pic, x, y, w, h, rise=45, pink=False):
    new = pic.copy()
    new[y : y + h, x : x + w] = [63, 55, 30]
    old = pic[y : y + h, x : x + w]
    if pink:
        old = cv2.addWeighted(old, 0.78, np.full_like(old, [107, 134, 228]), 0.22, 0)
    new[y - rise : y + h - rise, x : x + w] = old
    return new


def check_hover():
    """Check every face, plus red/ordinary and similar-looking substitutions."""
    codes = FACES + ("0m", "0p", "0s")
    substitutions = {"5m", "5p", "5s", "0m", "0p", "0s", "2m", "8m", "1s", "3s", "8s", "5z", "1z"}

    def hand(code):
        return "234m" + code + "99m234p4s222z2s"

    images = {code: board(unpack(hand(code)))[23:].copy() for code in codes}
    negatives = 0
    for code, image in images.items():
        result = read(position(hand(code)), tile=code)
        layout = replace(
            result.observation.layout, boxes=tuple(map(tuple, recognize_frame(image)["boxes"]))
        )
        planner = Planner()
        planner.observe(result, (1920, 1009), 1)
        target = planner.observe(result, (1920, 1009), 1.35)
        assert target is not None, (code, planner.note)
        for tint in (True, False):
            test = move(image, *layout.boxes[3], pink=tint)
            item = dict(view_data(result), boxes=layout.boxes)
            # Windows composites the overlay AFTER the game raises a tile.
            # Moving a crop of an already annotated screenshot erases this bug.
            before = render(image, item)
            after = render(test, item)
            assert matches(before, after, layout, target, hover=True), (code, tint)
            if code not in substitutions:
                continue
            for other, changed in images.items():
                if code != other:
                    altered = move(changed, *layout.boxes[3], pink=tint)
                    assert not matches(image, altered, layout, target, hover=True), (
                        code,
                        other,
                        tint,
                    )
                    negatives += 1
    print(
        f"OK   {len(codes)} normal/tinted lifted tiles, {negatives} rejected replacements",
        flush=True,
    )


def win_image(tsumo, factor):
    # Reuse the real discard (4m) for the synthetic ron hand.
    raw = frame("riichi" if tsumo else "chi")
    hand = "123456789m11122s" if tsumo else "123456789s111p4m"
    raw[858:1009, 250:1560] = board(unpack(hand))[23:][858:1009, 250:1560]
    raw[650:833, 874:1140] = [90, 50, 30]
    reference = load_image(DATA / "reference" / ("zimo.png" if tsumo else "hu.png"))
    src = cv2.resize(reference, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)
    h, w = src.shape[:2]
    x, y = 1004 - w // 2, 765 - h // 2
    dst = raw[y : y + h, x : x + w]
    mask = src.sum(2) > 0
    dst[mask] = src[mask]
    return raw


def check_wins(pipe):
    n = 0
    for tsumo, factor, width in product((False, True), (0.90, 0.94, 1.0), (1920, 1280)):
        expected = "自摸" if tsumo else "荣和"
        img = resize(win_image(tsumo, factor), width)
        pipe.reset()
        planner = Planner()
        for stamp in (1.0, 1.35):
            result = pipe.process(img, stamp)
            step = planner.observe(result, (width, img.shape[0]), stamp)
        assert result.reply.get("action") == expected, (expected, factor, width, result)
        assert step and step.label == expected, (expected, factor, width, planner.note, step)
        n += 1
    print(f"OK   {n} synthetic ron/tsumo cases", flush=True)


def samples():
    chi = frame("chi")
    kan = frame("decline-kan")
    reach = frame("riichi")
    menu = choose(chi, [["2m", "3m"], ["3m", "5m"], ["5m", "6m"]])
    return {
        "pass-2m": [(frame("pass-2m"), "过", None)],
        "chi": [(chi, "吃", None), (menu, "组合", None), (after_call(chi), "舍牌", "7s")],
        "north-dora": [(frame("north-dora"), "过", None)],
        "decline-kan": [(kan, "过", None), (play(kan), "舍牌", "2s")],
        "riichi": [(reach, "立直", None), (restrict(reach, 3), "舍牌", "5m")],
        "meld-wait": [(frame("meld-wait"), None, None)],
    }


def check_sequence(pipe, profile, width, case, steps):
    # Script the monotonic clock so a slow CI runner cannot fabricate stale samples.
    pipe.reset()
    now = 2.0
    pad = LocalPad()
    rect = (9182, -1920, 45, width, round(1009 * width / 1920))
    player = Autoplay(TestPointer(pad), locate=lambda: rect, grab=lambda _: live, clock=lambda: now)
    clicks = 0
    try:
        player.arm()
        assert player.active
        for index, (image, label, code) in enumerate(steps):
            raw = live = resize(image, width)
            prior = len(pad.events)
            context = (profile, width, case, index)
            for n in range(2):
                stamp = now
                result = pipe.process(live, stamp)
                now = stamp + 0.125
                display = player.process(rect, result, stamp, live)
                item = view_data(display)
                if item.get("ok"):
                    item["autoNote"] = "自动 · " + player.planner.note + "   F8 关闭"
                    live = render(raw, item)
                else:
                    live = raw
                if n == 0 or label is None:
                    assert not player.busy and len(pad.events) == prior, context
                else:
                    assert player.request, (context, player.planner.note, result)
                    step = player.request[-1]
                    assert step.label == label and (not code or step.move.tile == code), (
                        context,
                        step,
                    )
                    if step.kind == "hand":
                        live = render(move(raw, *step.box, rise=int(live.shape[0] * 0.045)), item)
                    now += 0.1
                    player.timer.stop()
                    player._commit()
                    player.return_timer.stop()
                    player._return()
                    assert pad.events[prior:] == [("down", *step.point), ("up", *step.point)], (
                        context,
                        pad.events,
                    )
                    clicks += 1
                now = stamp + 0.325
    finally:
        player.stop()
        pad.close()
    return clicks


def check_sequences(pipe, profile):
    cases = samples()
    clicks = frames = 0
    for width in (1920, 1600, 1440, 1366, 1280, 960):
        for case, steps in cases.items():
            clicks += check_sequence(pipe, profile, width, case, steps)
            frames += 2 * len(steps)
        print(f"OK   {profile} / {width}px / {clicks} cumulative Qt clicks", flush=True)
    assert (frames, clicks) == (120, 54)
    return frames, clicks
