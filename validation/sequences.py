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
    substitutions = {
        "5m",
        "5p",
        "5s",
        "0m",
        "0p",
        "0s",
        "2m",
        "8m",
        "1s",
        "3s",
        "8s",
        "5z",
        "1z",
    }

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


def check_dora_motion(pipe):
    """Move a highlight between recognition and a press, then change the tile."""
    reference = frame("nine-terminals")
    layout = pipe.process(reference, 1).observation.layout
    plan = Planner()
    for t in (2, 2.35):
        step = plan.observe(pipe.process(reference, t), (1920, 1009), t)
    assert step and step.label == "流局"
    x, y, w, h = layout.boxes[4]
    source = frame("right-chi")[866:1001, 271:357]
    yy, xx = np.indices((h, w))
    test = reference.copy()
    for pos in range(0, 151, 6):
        band = np.clip(1 - np.abs(xx + 0.46 * yy - pos) / 21, 0, 1)
        test[y : y + h, x : x + w] = np.clip(source + 140 * band[:, :, None], 0, 255).astype(
            np.uint8
        )
        observed = recognize_frame(test)
        assert observed["hand"] == step.move.before.hand and min(observed["scores"]) >= 0.71, pos
        assert matches(reference, test, layout, step), pos
    negatives = 0
    for code in FACES + ("0m", "0s", "0p"):
        if code == "1p":
            continue
        face = tile(code)[16:125, 3:77].copy()
        face[:19, 57:] = 222
        for pos in (40, 75, 101):
            band = np.clip(1 - np.abs(xx + 0.46 * yy - pos) / 21, 0, 1)
            test[y : y + h, x : x + w] = np.clip(
                cv2.resize(face, (w, h)) + 140 * band[:, :, None], 0, 255
            ).astype(np.uint8)
            assert not matches(reference, test, layout, step), (code, pos)
            negatives += 1
    print(f"OK   26 moving dora reflections, {negatives} rejected substitutions", flush=True)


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


def with_hand(raw, hand):
    pic = raw.copy()
    pic[858:, 245:1560] = board(unpack(hand))[23:][858:, 245:1560]
    return pic


def multi_menu(hand, labels):
    """Use one real discard + synthetic hand. Keep real action glyphs, never invent a slot."""
    result = with_hand(frame("chi"), hand)
    result[565:839, 590:1410] = [101, 60, 34]
    source = {
        "吃": "chi",
        "碰": "north-dora",
        "杠": "decline-kan",
        "流局": "nine-terminals",
        "立直": "riichi",
    }
    for slot, key in enumerate(reversed(labels)):
        x = 1275 - 270 * (slot % 3)
        y = 762 - (slot // 3) * 122
        if key == "荣和":
            icon = load_image(DATA / "reference" / "hu.png")
            icon = cv2.resize(icon, None, fx=0.94, fy=0.94, interpolation=cv2.INTER_AREA)
            h, w = icon.shape[:2]
            dest = result[y - h // 2 : y - h // 2 + h, x - w // 2 : x - w // 2 + w]
            mask = icon.sum(2) > 0
            dest[mask] = icon[mask]
        else:
            sx = 1275 if key == "过" else 1005
            sample = frame("chi" if key == "过" else source[key])
            result[y - 57 : y + 57, x - 115 : x + 120] = sample[705:819, sx - 115 : sx + 120]
    return result


def openings():
    real = frame("nine-terminals")
    return {
        "abort": [(real, "流局", None)],
        "orphans": [
            (with_hand(real, "19m19p139s123455z6s"), "过", "3s"),
            (play(with_hand(real, "19m19p139s123455z6s")), "舍牌", "3s"),
        ],
        "pairs": [
            (with_hand(real, "1199m1199p19s1123z"), "过", "9s"),
            (play(with_hand(real, "1199m1199p19s1123z")), "舍牌", "9s"),
        ],
    }


def menus():
    return {
        "top-chi": [(multi_menu("2344456m234p457s", ("吃", "碰", "杠", "过")), "吃", None)],
        "top-pon": [(multi_menu("23444m24556p678s", ("碰", "吃", "杠", "过")), "碰", None)],
        "five-ron": [
            (multi_menu("2344456m234p456s", ("吃", "碰", "杠", "荣和", "过")), "荣和", None)
        ],
        "triple": [(multi_menu("234456m234p4578s", ("吃", "碰", "过")), "过", None)],
    }


def check_partial_menus(pipe):
    """Never act on just the bottom row during a partially visible animation."""
    count = 0
    for name, steps in menus().items():
        if name == "triple":
            continue
        for width, cover in product((1920, 1280, 960), ("gone", "dim", "blurred", "cut")):
            image = steps[0][0].copy()
            skip = image[700:823, 1159:1396]
            if cover == "dim":
                skip[:] = np.uint8(skip * 0.17)
            elif cover == "blurred":
                skip[:] = cv2.GaussianBlur(skip, (21, 21), 6)
            elif cover == "gone":
                skip[:] = [89, 55, 32]
            else:
                skip[:, :84] = [89, 55, 32]
            pipe.reset()
            result = pipe.process(resize(image, width), 1.0)
            assert not result.reply.get("ok") and result.observation.status == "操作待确认", (
                name,
                width,
                cover,
                result,
            )
            count += 1
    print(f"OK   {count} partial menus withheld", flush=True)


def pon_turns():
    """Hold the table backdrop fixed and synthesize only the subsequent hand rows."""
    raw = frame("pon-green")
    steps = [(raw, "舍牌", "7m")]
    base = raw.copy()
    base[848:, 260:1290] = [96, 60, 36]
    base[848:, 271:1156] = raw[848:, 360:1245]
    base[755:816, 280:345] = [96, 60, 36]
    for code in ["1p", "9p", "1m"]:
        steps.append((base.copy(), None, None))
        drawn = base.copy()
        face = tile(code)
        face[16:36, 60:78] = 222
        drawn[871:1001, 1184:1270] = cv2.resize(
            face[15:127, 2:78], (86, 130), interpolation=cv2.INTER_AREA
        )
        steps.append((drawn, "舍牌", code))
    return steps


def wait_tray(image):
    """Synthetic two- and five-bamboo wait preview, rendered only after hover."""
    img = image.copy()
    img[682:820, 795:1080] = [25, 19, 16]
    for i, card in enumerate(["2s", "5s"]):
        face = tile(card)
        face[16:36, 60:78] = 222
        x = 846 + i * 94
        img[712:788, x : x + 48] = cv2.resize(
            face[15:127, 2:78], (48, 76), interpolation=cv2.INTER_AREA
        )
    return img


def check_pon_overlays(pipe):
    """Keep transient effects separate from actionable or ambiguous controls."""
    original = frame("pon-green")
    effect = original.copy()
    effect[680:827, 1150:1550] = load_image(DATA / "details/click-effect.png")
    pipe.reset()
    result = pipe.process(effect, 1)
    planner = Planner()
    planner.observe(result, (1920, 1009), 1)
    target = planner.observe(result, (1920, 1009), 1.35)
    assert target and target.index == 0 and target.move.tile == "7m", planner.note
    layout = result.observation.layout
    assert not layout.uncertain_controls and not layout.marks
    # An actual face in the same location must still count as a partial menu.
    effect[718:813, 1468:1528] = 225
    assert recognize_frame(effect)["choice_uncertain"]
    raised = move(original, *target.box)
    preview = wait_tray(raised)
    assert matches(original, preview, layout, target, hover=True)
    assert not matches(original, wait_tray(original), layout, target, hover=True)
    assert not matches(original, preview, layout, target)
    # Both small faces and a dark panel are present but the board changed.
    for area in (
        (slice(338, 426), slice(897, 1031)),
        (slice(859, 984), slice(271, 357)),
        (slice(855, 988), slice(450, 528)),
        (slice(702, 814), slice(1154, 1355)),
    ):
        hidden = preview.copy()
        hidden[area] = 175
        assert not matches(original, hidden, layout, target, hover=True), area
    for case in ("riichi", "north-dora", "decline-kan", "nine-terminals"):
        controls = raised.copy()
        controls[665:820, 835:1420] = frame(case)[665:820, 835:1420]
        assert not matches(original, controls, layout, target, hover=True), case
    options = choose(raised, [["2m", "3m"], ["3m", "5m"]])
    assert not matches(original, options, layout, target, hover=True)
    print("OK   post-pon click effects, wait preview, changed faces and real menus", flush=True)


def glide(clean, pos, *, staggered=False, whole=False):
    new = clean.copy()
    regions = [(1069, 866, 86, 135, 0), (1186, 866, 85, 135, 6)]
    if staggered or whole:
        regions.append((1062, 226, 48, 39, 13))
    for x, y, w, h, shift in regions:
        yy, xx = np.indices((h, w))
        phase = (pos + 20 + 8 * shift) % 208 - 20 if staggered else pos
        axis = xx * 86 / w + 0.46 * yy * 135 / h if staggered or whole else xx + 0.46 * yy
        band = np.clip(1 - abs(axis - phase) / 20, 0, 1)
        new[y : y + h, x : x + w] = np.clip(
            clean[y : y + h, x : x + w] + band[:, :, None] * 146, 0, 255
        )
    return new


class _OffHandPointer(TestPointer):
    def clear_of_hand(self, rect):
        return self.target is None


def _clip_discard(pipe, clean, expected, width):
    """Two presses on a lifting dora, then two more frames with no third press."""
    rect = (9182, -1920, 45, width, round(1009 * width / 1920))
    clock = 1.0
    live = None
    pad = LocalPad()
    auto = Autoplay(
        _OffHandPointer(pad), locate=lambda: rect, grab=lambda _: live, clock=lambda: clock
    )
    idx = 9 if expected == "7z" else 10
    box = (1069, 866, 86, 135) if idx == 9 else (1186, 866, 85, 135)
    previous = None
    hint = None
    pipe.reset()
    auto.arm()
    try:
        for n, phase in enumerate((None, 44, 108, 164, 172, 180, 12)):
            raw = frame("double-dora") if phase is None else glide(clean, phase, staggered=True)
            lifted = n >= 2
            live = resize(move(raw, *box) if lifted else raw, width)
            # The recorder sees an intermediate frame between two decisions.
            older = resize(move(clean, *box) if lifted else clean, width)
            if hint:
                live = render(live, hint)
                older = render(older, hint)
            stamp = clock
            history = (older, previous) if previous is not None else (older,)
            result = pipe.process_clip(live, stamp, history)
            previous = live
            clock += 0.125
            hint = view_data(auto.process(rect, result, stamp, live))
            key = (expected, width, n)
            assert (
                result.reply.get("tile") == expected and not result.observation.board.warnings
            ), key
            assert bool(auto.request) == (n in (1, 4)), (key, auto.planner.note)
            if auto.request:
                step = auto.request[-1]
                assert step.index == idx and step.confirm == (n == 4), key
                fresh = glide(clean, 68 if n == 1 else 140, staggered=True)
                live = render(resize(move(fresh, *box), width), hint)
                clock += 0.085
                auto.timer.stop()
                auto._commit()
                auto.return_timer.stop()
                auto._return()
                assert pad.events[-2:] == [("down", *step.point), ("up", *step.point)], (
                    key,
                    auto.planner.note,
                )
            clock = stamp + 0.35
        assert len(pad.events) == 4 and abs(pad.events[0][1] - pad.events[2][1]) <= 1
        assert abs(pad.events[0][2] - pad.events[2][2] - 45 * width / 1920) < 3
        return 7, 2
    finally:
        auto.stop()
        pad.close()


def check_short_recording(pipe, expected):
    from recognition.clip import clear_glints
    from recognition.table import _boxes, _hand_boxes

    clean = frame("double-dora")
    clean[866:1001, 1069:1155] = frame("pon-green")[866:1001, 1069:1155]
    clean[866:1001, 1186:1271] = cv2.resize(frame("riichi")[866:1001, 360:446], (85, 135))
    clean[226:265, 1062:1110] = load_image(DATA / "details" / "river-3m.png")
    frames = clicks = 0
    pipe.reset()
    for width in (1920, 1280, 960):
        base = resize(clean, width)
        lit = resize(glide(clean, 76, whole=True), width)
        original = lit.copy()
        boxes = _boxes(lit)
        hand, scale, top = _hand_boxes(lit, boxes)
        earlier = resize(glide(clean, 52, whole=True), width)
        checked = clear_glints(lit, (earlier, base), boxes, hand, scale, top)
        assert checked is not lit and np.array_equal(lit, original)
        # Compare the centers, away from antialiased tile edges.
        for x, y, w, h in hand[-2:] + [recognize_frame(lit)["river_boxes"][2][0]]:
            sl = np.s_[y + 2 : y + h - 2, x + 2 : x + w - 2]
            assert np.array_equal(checked[sl], base[sl]), (width, x)
        sample = pipe.process_clip(lit, 1.0, (earlier, base))
        assert sample.reply.get("tile") == expected and not sample.observation.board.warnings
        n, k = _clip_discard(pipe, clean, expected, width)
        frames += n
        clicks += k
        pipe.reset()
    print(f"OK   {expected} / synchronous flash, {frames} frames, {clicks} Qt clicks", flush=True)
    return frames, clicks


def check_dual_dora(pipe, expected):
    """Two moving highlights must keep one strategy choice and one physical target."""
    original = frame("double-dora")
    clean = original.copy()
    clean[866:1001, 1069:1155] = frame("pon-green")[866:1001, 1069:1155]
    clean[866:1001, 1186:1271] = cv2.resize(frame("riichi")[866:1001, 360:446], (85, 135))
    pipe.reset()
    planner = Planner()
    baseline = pipe.process(clean, 1.0)
    planner.observe(baseline, (1920, 1009), 1.0)
    target = planner.observe(baseline, (1920, 1009), 1.3)
    assert target and target.move.tile == expected, planner.note
    layout = baseline.observation.layout
    for i, phase in enumerate(range(-20, 181, 8)):
        current = glide(clean, phase)
        result = pipe.process(current, 2 + i * 0.25)
        assert (
            result.reply.get("tile") == expected
            and result.reply.get("strategy") == baseline.reply["strategy"]
        ), (phase, result.reply)
        assert (
            result.observation.board.hand == baseline.observation.board.hand
            and not result.observation.board.warnings
        )
        assert matches(clean, move(current, *target.box), layout, target, hover=True), phase
    # Vary the two hand highlights and the opponent's first discard
    # independently. The real frame already has a glint at all three sites.
    unlit = clean.copy()
    unlit[226:265, 1062:1110] = load_image(DATA / "details" / "river-3m.png")
    previous = original
    for i, phase in enumerate(range(-20, 181, 8)):
        current = glide(unlit, phase, staggered=True)
        result = pipe.process(current, 10 + i * 0.25)
        assert result.observation.board == baseline.observation.board, (
            phase,
            result.observation,
        )
        assert result.reply.get("strategy") == baseline.reply["strategy"], (phase, result.reply)
        assert result.reply.get("tile") == expected, (phase, result.reply)
        hovered = move(current, *target.box)
        for before in (previous, original):
            assert matches(before, hovered, layout, target, hover=True), phase
        previous = current
    x, y, w, h = target.box
    rejected = 0
    for code in FACES + ("0m", "0s", "0p"):
        if code == expected:
            continue
        face = tile(code)[16:125, 3:77].copy()
        face[:19, 57:] = 222
        other = clean.copy()
        other[y : y + h, x : x + w] = cv2.resize(face, (w, h))
        for phase in (25, 54, 78, 110):
            changed = move(glide(other, phase), *target.box)
            for before in (clean, original):
                assert not matches(before, changed, layout, target, hover=True), (code, phase)
                rejected += 1
    assert rejected == 288
    print(
        f"OK   {expected} / 26 aligned and 26 staggered reflections, {rejected} rejected replacements",
        flush=True,
    )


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
        "pon-green": pon_turns(),
        "double-dora": [(frame("double-dora"), "舍牌", "3m")],
        "late-melds": [(frame("late-melds"), None, None)],
        **openings(),
        **menus(),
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
                    if (
                        case
                        in (
                            "top-chi",
                            "top-pon",
                            "five-ron",
                            "triple",
                            "abort",
                            "orphans",
                            "pairs",
                        )
                        and not index
                    ):
                        expected = {
                            "top-chi": (1275, 640),
                            "top-pon": (1275, 640),
                            "five-ron": (1005, 762),
                            "triple": (1275, 762),
                            "abort": (1005, 762),
                            "orphans": (1275, 762),
                            "pairs": (1275, 762),
                        }[case]
                        assert all(
                            abs(x * 1920 / width - t) < 14 for x, t in zip(step.point, expected)
                        ), (context, step)
                        n_buttons = {
                            "top-chi": 4,
                            "top-pon": 4,
                            "five-ron": 5,
                            "triple": 3,
                        }.get(case, 2)
                        assert len(result.observation.layout.verified) == n_buttons, (
                            context,
                            result,
                        )
                    assert step.label == label and (not code or step.move.tile == code), (
                        context,
                        step,
                    )
                    if step.kind == "hand":
                        if case == "pon-green":
                            assert step.index == (0 if not index else 10), (context, step.index)
                            raw = resize(wait_tray(image), width)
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
    assert (frames, clicks) == (336, 138)
    return frames, clicks
