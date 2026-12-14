"""Offline state, decision and repaint checks on the reviewed game screenshots."""

import os
from pathlib import Path

import cv2
import numpy as np
from PyQt5.QtGui import QFontDatabase, QImage, QPainter

from data import CASES, DATA, frame, read, resize
from presentation.markers import paint
from presentation.text import view_data
from recognition.table import recognize_frame
from recognition.winds import read_winds
from test_recognition import tile


def load_fonts():
    """Offscreen Qt on Windows can have an empty system font database."""
    if "Microsoft YaHei UI" not in QFontDatabase().families():
        folder = Path(os.environ["WINDIR"]) / "Fonts"
        for face in ("msyh.ttc", "msyhbd.ttc", "simsun.ttc", "simhei.ttf"):
            if (folder / face).is_file():
                QFontDatabase.addApplicationFont(str(folder / face))
    if not QFontDatabase().families():
        raise RuntimeError("离屏预览需要 Windows 中文字体，请安装微软雅黑或宋体。")


def render(image, item):
    """Paint the same overlay as the desktop client, into a memory buffer."""
    h, w = image.shape[:2]
    raw = QImage(image.data, w, h, image.strides[0], QImage.Format_BGR888).copy()
    painter = QPainter(raw)
    try:
        paint(painter, (w, h), item)
    finally:
        painter.end()
    buf = raw.convertToFormat(QImage.Format_RGB32)
    pixels = buf.bits()
    pixels.setsize(buf.sizeInBytes())
    return np.frombuffer(pixels, np.uint8).reshape(h, -1, 4)[:, :w, :3].copy()


def check_inputs():
    crop = CASES["wind-detail"]
    small = frame("wind-detail")
    actual = read_winds(small, **crop["crop"])
    assert actual == (crop["board"]["round"], crop["board"]["seat"]), actual
    try:
        recognize_frame(small)
    except ValueError:
        pass
    else:
        raise AssertionError("A scoreboard alone must never be recognized as a full board.")
    for kind, hand, melds in [
        (0, "234p1z3m", ["666z", "234m", "789p"]),
        (1, "1234506789m5z50p0s", []),
    ]:
        for scale in ("1", "0.75"):
            image = read(DATA / "details" / f"synthetic{kind}_{scale}.png")
            for ext in (".png", ".jpg", ".webp"):
                ok, encoded = cv2.imencode(ext, image)
                assert ok, ext
                table = recognize_frame(cv2.imdecode(encoded, cv2.IMREAD_COLOR))
                assert (table["hand"], table["melds"], table["dora"]) == (hand, melds, "5z"), (
                    kind,
                    scale,
                    ext,
                )
    print("OK   scoreboard crop and 12 synthetic format/size cases", flush=True)


def check_values(expected, actual, context):
    for key, value in expected.items():
        found = actual.get(key)
        if key == "actions" and found is not None:
            found, value = sorted(found), sorted(value)
        if key not in actual or found != value:
            raise AssertionError(f"{context} / {key}: expected {value!r}, got {found!r}")


def remove_glow(image):
    result = image.copy()
    region = result[177:310, 883:1043]
    b, g, r = cv2.split(region)
    green = (g > 207) & (cv2.subtract(g, r) > 35) & (cv2.subtract(g, b) > 12)
    region[green] = (76, 61, 36)
    return result


def check_source(pipe, run):
    image = frame("pass-2m")
    other = image.copy()
    face = tile("8m")[16:125, 3:77].copy()
    face[:19, 57:] = 222
    other[226:265, 960:1008] = cv2.resize(np.rot90(face, 2), (48, 39), interpolation=cv2.INTER_AREA)
    for pic, word in [(remove_glow(image), "谁"), (other, "对家")]:
        pipe.reset()
        _, result = run(pic)
        assert not result["ok"] and word in result["message"], result
    before = image.copy()
    before[180:311, 912:1011] = image[180:311, 802:901]
    before[660:835, 850:1533] = image[660:835, 850:1533].mean(axis=(0, 1)).astype("uint8")
    for stamp, interval in [(2, 1), (5, 7)]:
        pipe.reset()
        run(before, stamp)
        _, result = run(remove_glow(image), stamp + interval)
        if interval == 1:
            assert result.get("source") == "对家打二万", result
        else:
            assert not result["ok"], result
    pipe.reset()
    _, known = run(image, 30)
    assert (known["round"], known["seat"]) == ("E", "E")
    cover = image.copy()
    cover[278:520, 785:1134] = 0
    _, unknown = run(cover, 31)
    assert unknown["round"] is None and unknown["seat"] is None, unknown


def replay(pipe, profile, full):
    runs = 0

    def run(image, stamp=1):
        nonlocal runs
        result = pipe.process(image, stamp)
        runs += 1
        return result, view_data(result)

    for name, case in CASES.items():
        if "crop" in case:
            continue
        broad = full and name == "pass-2m" and profile == "rules"
        widths = (1920,) if not full else (1920, 1280, 960)
        if broad:
            widths = (2560, 1920, 1600, 1440, 1366, 1280, 1100, 960, 854, 800)
        for title in (True, False) if broad else (False,):
            source = frame(name, title=title)
            for width in widths:
                pipe.reset()
                image = resize(source, width)
                result, item = run(image)
                where = (profile, name, width, title)
                if not item.get("ok"):
                    raise AssertionError((where, item))
                if width == 1920 and not title:
                    check_values(case["board"], result.observation.board.to_wire(), where)
                check_values(case["advice"], item, where)
                if full and width in (1280, 1920):
                    annotated = render(image, item)
                    if name == "chi" and width == 1920:
                        # The real top line includes a gold recommendation and a pale reason.
                        top = annotated[:28, 550:1370]
                        b, g, r = cv2.split(top)
                        assert (
                            np.count_nonzero((r > 210) & (g > 150) & (b < 135)) > 80
                        ), "Missing caption"
                    _, repainted = run(annotated, 1.9)
                    for key in (
                        "action",
                        "indices",
                        "round",
                        "seat",
                        "tile",
                        "doraNames",
                        "doraCount",
                        "declinedKan",
                        "source",
                    ):
                        assert item.get(key) == repainted.get(key), (where, key, item, repainted)
                if full and name == "riichi" and width == 1920 and profile == "rules":
                    image[670:824, 835:1555] = [90, 60, 47]
                    _, after = run(image, 4)
                    assert after.get("action") == "打" and after.get("tile") == "5m", after
    if full:
        check_source(pipe, run)
    return runs
