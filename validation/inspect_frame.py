"""Replay a bundled table through the real reader and an optional local engine.

Only a chosen fixture is decoded. No foreground windows, controller, hotkeys or
mouse drivers are constructed. Output is UTF-8 JSON on stdout.
"""

import argparse
import json
import os
from pathlib import Path
import sys

import cv2

from data import CASES, DATA, frame

ROOT = DATA.parent / "src"
sys.path.insert(0, str(ROOT))

from core.validation import validate_observation
from decision.engine import load_config
from overlay import build_pipeline
from recognition.reader import TableReader


def analyze(name, *, state_only=False, engine=None):
    image = frame(name)
    if state_only:
        reader = TableReader()
        try:
            obs = reader.read(image, 1.0)
            if obs.status or obs.board is None:
                raise ValueError(obs.status or "无法识别牌桌")
            validate_observation(obs, image.shape[1], image.shape[0])
            return {"state": obs.board.to_wire()}, image, None
        finally:
            reader.close()
    config = load_config(engine)
    pipeline = build_pipeline(config)
    try:
        result = pipeline.process(image, 1.0)
        board = result.observation.board
        return (
            {
                "engine": config.key,
                "state": board.to_wire() if board else None,
                "advice": result.reply,
            },
            image,
            result,
        )
    finally:
        pipeline.close()


def preview(path, image, result):
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["QT_SCALE_FACTOR"] = "1"
    sys.path.insert(0, str(ROOT / "tests"))
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication
    from presentation.text import view_data
    from replay import load_fonts, render

    if not result.reply.get("ok"):
        raise ValueError(result.reply.get("message", "没有可绘制的建议"))
    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling, True)
    app = QApplication([])
    load_fonts()
    ok, encoded = cv2.imencode(".png", render(image, view_data(result)))
    if not ok:
        raise ValueError("PNG 编码失败")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        target.write(encoded.tobytes())
    app.quit()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=[k for k, v in CASES.items() if "crop" not in v])
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--state-only", action="store_true", help="Skip the decision engine.")
    modes.add_argument("--engine", help="Engine name from src/engines.json.")
    parser.add_argument(
        "--render", type=Path, help="Create a new annotated PNG without desktop access."
    )
    args = parser.parse_args()
    if args.render and (args.state_only or args.render.suffix.lower() != ".png"):
        parser.error("--render requires a .png path and a decision engine")
    try:
        info, image, result = analyze(args.case, state_only=args.state_only, engine=args.engine)
        if args.render:
            preview(args.render, image, result)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
