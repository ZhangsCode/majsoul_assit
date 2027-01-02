"""Regenerate only the small, fixed text features from reviewed result screens."""

from pathlib import Path

import cv2
import numpy as np

SRC = Path(__file__).resolve().parents[1]
PAGES = SRC.parent / "validation" / "settlement"
# Half-open text crops on the original 1920 x 1032 screenshots, including the title bar.
CROPS = {
    "end": ("ranking", 891, 80, 990, 132),
    "ok": ("ranking", 1649, 923, 1737, 971),
    "reward": ("reward", 815, 215, 1127, 297),
    "again": ("rematch", 1346, 923, 1510, 971),
    "replay": ("rematch", 1705, 128, 1817, 161),
    "title": ("rematch-dialog", 870, 227, 1050, 281),
    "question": ("rematch-dialog", 851, 543, 1079, 585),
    "cancel": ("rematch-dialog", 1081, 740, 1169, 788),
}


def features():
    result = {}
    for key, (page, x, y, right, bottom) in CROPS.items():
        data = (PAGES / (page + ".png")).read_bytes()
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
        assert image.shape == (1032, 1920)
        result[key] = image[y:bottom, x:right]
    # Anonymous dialog only. Origin (595, 300) in the 1920 x 1009 client.
    path = PAGES.parent / "details" / "offline.png"
    dialog = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    assert dialog.shape == (399, 725)
    for key, left, right in (
        ("idle_start", 640, 775),
        ("idle_reason", 775, 944),
        ("idle_system", 975, 1112),
        ("idle_end", 1112, 1248),
    ):
        result[key] = dialog[134:176, left - 595 : right - 595]
    path = PAGES.parent / "details" / "return.png"
    dialog = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    assert dialog.shape == (405, 720)
    for key, left, right in (
        ("away_detect", 632, 801),
        ("away_status", 801, 970),
        ("away_change", 1003, 1138),
        ("away_auto", 1137, 1239),
    ):
        result[key] = dialog[131:173, left - 600 : right - 600]
    result["away_tail"] = dialog[173:214, 29:75]
    result["away_button"] = dialog[326:373, 300:421]
    path = PAGES.parent / "details" / "wait-players.png"
    text = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_GRAYSCALE)
    assert text.shape == (40, 264)
    result["wait_players"] = text
    return result


if __name__ == "__main__":
    np.savez_compressed(SRC / "recognition" / "settlement_features.npz", **features())
