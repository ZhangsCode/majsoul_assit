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
from core.contracts import SEATS, unpack
from decision.engine import load_config
from overlay import build_pipeline
from presentation.text import tile_name
from recognition.reader import TableReader
from recognition.table import recognize_frame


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
    if config.key == "jianyang":
        from decision.jianyang import installed

        if not installed():
            raise ValueError("请先双击项目中的「安装JianYangAI.cmd」安装可选模型。")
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


def grid_preview(path, image, state):
    """Draw the raw measurements independently of the live click-through overlay."""
    from PIL import Image, ImageDraw, ImageFont

    if not state:
        raise ValueError("未定位到牌桌")
    data = recognize_frame(image)
    header = 68
    canvas = Image.new("RGB", (image.shape[1], image.shape[0] + header), "#0c2830")
    canvas.paste(Image.fromarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB)), (0, header))
    drawing = ImageDraw.Draw(canvas)
    fonts = Path(os.environ["WINDIR"]) / "Fonts"
    font = ImageFont.truetype(str(fonts / "msyh.ttc"), 24)
    code_font = ImageFont.truetype(str(fonts / "consolab.ttf"), 21)
    hand, river, meld, last = "#72ffcf", "#87cfff", "#f3a8ff", "#ffce55"

    def outline(rect, color, width=2):
        x, y, w, h = rect
        drawing.rectangle(
            (x, y + header, x + w - 1, y + header + h - 1), outline=color, width=width
        )

    source = state["last"]
    for seat, boxes in enumerate(data["river_boxes"]):
        for rect in boxes:
            outline(rect, river)
        if source and source["seat"] == seat and boxes:
            outline(boxes[-1], last, 4)
    for boxes in data["meld_boxes"]:
        for rect in boxes:
            outline(rect, meld)
    for rect, code in zip(data["boxes"], unpack(data["hand"])):
        outline(rect, hand)
        x, y, w, _ = rect
        drawing.text(
            (x + w // 2, y + header - 13),
            code,
            fill=hand,
            font=code_font,
            anchor="mm",
            stroke_width=2,
            stroke_fill="#0c2830",
        )
    label = SEATS[source["seat"]] + "打" + tile_name(source["tile"]) if source else "无已确认来牌"
    legend = [
        (34, "majsoul_assit   /   离线识别", "white"),
        (435, f"手牌  {len(data['boxes'])} 张", hand),
        (738, "牌河  " + " · ".join(str(len(b)) for b in data["river_boxes"]), river),
        (1190, f"副露正面  {sum(map(len,data['meld_boxes']))} 张", meld),
        (1560, label, last),
    ]
    for x, value, color in legend:
        drawing.text((x, header // 2), value, font=font, fill=color, anchor="lm")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as target:
        canvas.save(target, format="PNG")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", choices=[k for k, v in CASES.items() if "crop" not in v])
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--state-only", action="store_true", help="Skip the decision engine.")
    modes.add_argument("--engine", help="Engine name from src/engines.json.")
    parser.add_argument(
        "--render", type=Path, help="Create a new annotated PNG without desktop access."
    )
    parser.add_argument(
        "--grid", type=Path, help="Export the measured hand, river, meld and last-discard boxes."
    )
    args = parser.parse_args()
    if args.render and (args.state_only or args.render.suffix.lower() != ".png"):
        parser.error("--render requires a .png path and a decision engine")
    if args.grid and args.grid.suffix.lower() != ".png":
        parser.error("--grid requires a .png path")
    if args.grid and args.render and args.grid.resolve() == args.render.resolve():
        parser.error("--grid and --render require distinct files")
    try:
        info, image, result = analyze(args.case, state_only=args.state_only, engine=args.engine)
        if args.render:
            preview(args.render, image, result)
        if args.grid:
            grid_preview(args.grid, image, info["state"])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(info, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    if not sys.stdout.isatty():
        sys.stdout.reconfigure(encoding="utf-8")
    main()
