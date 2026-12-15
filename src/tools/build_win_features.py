"""Rebuild offline win-button descriptors from a local MIT wrapper checkout."""

import argparse
import hashlib
from pathlib import Path
import sys

import cv2
import numpy as np

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from recognition.menu import win_ink

CHECKSUMS = {
    "hu": "5f776528462559c30baffb74a4f0202b5858f23defabbe5ffd1d6d78373010ba",
    "zimo": "c64b1a560ced08f54b46e28faff6af8c1d553bf662a60c8cb17283da4b750604",
}


def descriptors(folder):
    features = {}
    for name, checksum in CHECKSUMS.items():
        raw = (folder / (name + ".png")).read_bytes()
        if hashlib.sha256(raw).hexdigest() != checksum:
            raise ValueError("模板校验失败 " + name)
        tile = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_GRAYSCALE)
        x, y, w, h = cv2.boundingRect((tile > 162).astype(np.uint8))
        # Only brush-stroke areas. Reconstruct a neutral gray surround.
        region = tile[max(0, y - 11) : y + h + 11, x - 10 : x + w + 10].copy()
        region[region < 5] = 66
        features[name] = cv2.resize(region, None, fx=0.422, fy=0.422, interpolation=cv2.INTER_AREA)
        color = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
        ink = win_ink(color, "荣和" if name == "hu" else "自摸")
        features[name + "_ink"] = cv2.resize(
            ink, None, fx=0.422, fy=0.422, interpolation=cv2.INTER_AREA
        )
    return features


def build(folder):
    features = descriptors(folder)
    target = Path(__file__).resolve().parents[1] / "recognition" / "win_features.npz"
    np.savez_compressed(target, **features)
    print(target, {k: v.shape for k, v in features.items()})


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("templates", type=Path, help="path to majsoul_wrapper/action/template")
    build(p.parse_args().templates)
