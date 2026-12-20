"""Read only local, curated PNGs. Coordinates in cases.json use the original frame."""

import hashlib
import json
from pathlib import Path

import cv2
import numpy as np

DATA = Path(__file__).resolve().parent
CASES = json.loads((DATA / "cases.json").read_text("utf-8"))
TITLE_HEIGHT = 23
# Bounds are half-open (left, top, right, bottom), including the title bar in Y.
MASKS = (
    (6, 263, 209, 463),
    (1322, 33, 1444, 161),
    (1299, 158, 1480, 231),
    (1667, 262, 1868, 462),
    (390, 673, 586, 864),
)


def read(path):
    image = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(path)
    return image


def frame(name, *, title=False):
    image = read(DATA / "frames" / (name + ".png"))
    if "crop" in CASES[name] or title:
        return image
    return image[TITLE_HEIGHT:].copy()


def resize(image, width):
    height = round(width * image.shape[0] / image.shape[1])
    return cv2.resize(image, (width, height), interpolation=cv2.INTER_AREA)


def check_assets():
    from PIL import Image

    expected = json.loads((DATA / "sha256.json").read_text("utf8"))
    actual = {
        file.relative_to(DATA).as_posix(): hashlib.sha256(file.read_bytes()).hexdigest()
        for directory in ("frames", "details", "reference", "settlement")
        for file in (DATA / directory).glob("*.png")
    }
    if expected != actual:
        diff = sorted(
            k for k in expected.keys() | actual.keys() if expected.get(k) != actual.get(k)
        )
        raise ValueError(f"Image manifest mismatch: {diff}")
    if set(CASES) != {p.stem for p in (DATA / "frames").glob("*.png")}:
        raise ValueError("Every screenshot needs exactly one case.")
    tables = [(DATA / "frames" / (name + ".png"), case) for name, case in CASES.items()]
    pages = [(p, {}) for p in (DATA / "settlement").glob("*.png")]
    for path, case in tables + pages:
        with Image.open(path) as im:
            if im.mode != "RGB" or im.info or im.n_frames != 1:
                raise ValueError(f"Unreviewed image format or metadata in {path.name}")
            if "crop" in case:
                if im.size != (341, 239):
                    raise ValueError(path)
                continue
            if im.size != (1920, 1032):
                raise ValueError(path)
            masks = MASKS
            if path.stem == "ranking":
                masks += (
                    (813, 205, 1260, 256),
                    (950, 413, 1284, 456),
                    (1030, 580, 1370, 622),
                    (1128, 747, 1488, 789),
                )
            for rect in masks:
                if im.crop(rect).getcolors(1) != [
                    ((rect[2] - rect[0]) * (rect[3] - rect[1]), (28, 46, 66))
                ]:
                    raise ValueError(f"Missing privacy mask: {path.name} {rect}")
            if im.crop((0, 0, 1920, TITLE_HEIGHT)).getcolors(1) != [
                (1920 * TITLE_HEIGHT, (164, 164, 164))
            ]:
                raise ValueError(f"Unexpected title bar: {path.name}")
    print(
        f"OK   {len(expected)} PNG checksums, {len(CASES)} cases and screenshot masks", flush=True
    )
