"""Re-derive the shipped sets of reference arrays without changing them."""

import cv2
import numpy as np

from data import CASES, DATA, frame, resize
from recognition import scoreboard as digits
from recognition.table import _boxes, _hand_boxes
from recognition.winds import CORNERS
from tools.build_win_features import descriptors


def buttons():
    # Original screenshot coordinates, including its 23 px title bar.
    regions = {
        "chi": ("chi", (953, 741, 1049, 829), (44, 40)),
        "skip": ("chi", (1197, 745, 1353, 825), (70, 36)),
        "pon": ("north-dora", (952, 741, 1050, 829), (44, 40)),
        "kan": ("decline-kan", (952, 741, 1050, 829), (44, 40)),
        "reach": ("riichi", (936, 739, 1090, 829), (69, 40)),
        "abort": ("nine-terminals", (928, 739, 1086, 829), (71, 40)),
    }
    result = {}
    for key, (name, (x, y, r, b), size) in regions.items():
        region = frame(name, title=True)[y:b, x:r]
        gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
        result[key] = cv2.resize(gray, size, interpolation=cv2.INTER_AREA)
    return result


def glyph(mask):
    x, y, w, h = cv2.boundingRect((mask >= 96).astype("uint8"))
    values = cv2.resize(mask[y : y + h, x : x + w], (32, 32)).astype(np.float32) / 255
    values = cv2.GaussianBlur(values, (5, 5), 1.1)
    values -= values.mean()
    return values / np.linalg.norm(values)


def winds():
    samples = []
    labels = []
    for name, seat in (("meld-wait", 0), ("chi", 2)):
        image = frame(name, title=True)
        _, scale, top = _hand_boxes(image, _boxes(image))
        center = image.shape[1] / 2
        matrix = np.float32(
            [[scale * 0.001, 0, center - 0.18 * scale], [0, scale * 0.001, top + 0.28 * scale]]
        )
        board = cv2.warpAffine(
            image, matrix, (360, 240), flags=cv2.WARP_INVERSE_MAP | cv2.INTER_LINEAR
        )
        row = []
        for offset, (x, y) in enumerate(CORNERS):
            chip = board[y - 13 : y + 13, x - 21 : x + 21].astype(float)
            mask = (
                (118 - chip[:, :, 2]) * 2.5
                if (seat + offset) % 4 == 0
                else (chip[:, :, 1] - 53) * 2.2
            )
            mask = np.clip(mask, 0, 255).astype("uint8")
            row.append(cv2.resize(np.rot90(mask, -offset), (64, 64)))
        samples.extend(row[-seat:] + row[:-seat])
        labels.extend("ESWN")
        if seat == 0:
            b, g, r = cv2.split(board.astype(np.float32))
            cyan = np.clip((np.minimum(b - r, g - r) - 12) * 2.4, 0, 255).astype("uint8")
            samples.append(cyan[80:110, 140:171])
            labels.append("E")
            anchor = cyan[81:110, 193:221]
    return dict(
        anchor=anchor, labels=np.array(labels), refs=np.float32([glyph(v) for v in samples])
    )


def numbers():
    """Build small digit prototypes, never save a full scoreboard or account information."""
    samples = {key: [] for key in ("score", "wall", "number", "stick")}

    def add(group, cells, value):
        if len(cells) != len(value):
            return
        for cell, digit in zip(cells, value):
            feature = digits.glyph(cell)
            if feature is not None:
                samples[group].append((int(digit), feature))

    for name, case in CASES.items():
        # Holdouts are verified at every scale but never become digit templates.
        if "crop" in case or case.get("numberHoldout"):
            continue
        ref = case["board"]
        full = frame(name)
        for width in (1920, 1280, 960, 800):
            image = resize(full, width)
            _, scale, top = _hand_boxes(image, _boxes(image))
            _, _, aligned = digits.register_board(image, scale, top)
            gold, cyan = digits.masks(aligned)
            for i, value in enumerate(ref["points"]):
                add("score", digits.score_cells(gold, i), str(value))
            index, wall = digits.centre_cells(cyan)
            add("number", [index], str(ref["handNumber"]))
            add("wall", wall, str(ref["remaining"]).zfill(2))
            strip = digits.counter_strip(image, scale, top)
            for i, key in enumerate(("riichiSticks", "honba")):
                add("stick", digits.counter_cells(strip, i), str(ref[key]))
    # Both positions have the same brush digits. Include the remaining round
    # numerals and slanted synthetic numerals for the less frequent counts.
    samples["stick"].extend(pair for pair in samples["number"] if pair[0] >= 2)
    for digit in range(2, 10):
        for font in (cv2.FONT_HERSHEY_SIMPLEX, cv2.FONT_HERSHEY_DUPLEX):
            tile = np.zeros((40, 45), np.uint8)
            cv2.putText(tile, str(digit), (5, 33), font, 1.2, 255, 4, cv2.LINE_AA)
            tile = cv2.warpAffine(tile, np.float32([[1, -0.24, 9], [0, 1, 0]]), (45, 40))
            add("stick", [tile], str(digit))
    out = {}
    for name, pairs in samples.items():
        labels, refs = zip(*pairs)
        out[name] = np.stack(refs)
        out[name + "_labels"] = np.uint8(labels)
    image = frame("chi")
    _, scale, top = _hand_boxes(image, _boxes(image))
    out["east"] = digits.room_mask(image, scale, top)[9:42, 168:258]
    return out


def check_features():
    expected = {
        "action": buttons(),
        "wind": winds(),
        "win": descriptors(DATA / "reference"),
        "number": numbers(),
    }
    for name, arrays in expected.items():
        file = DATA.parent / "src" / "recognition" / (name + "_features.npz")
        with np.load(file, allow_pickle=False) as supplied:
            if set(supplied.files) != set(arrays):
                raise ValueError(file)
            for key, array in arrays.items():
                if array.dtype.kind == "f":
                    np.testing.assert_allclose(
                        supplied[key], array, atol=1e-6, rtol=0, err_msg=key
                    )
                else:
                    np.testing.assert_array_equal(supplied[key], array, err_msg=key)
    print("OK   action, wind, win and number features rebuilt in memory", flush=True)
