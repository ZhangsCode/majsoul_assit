"""Run local, screen-free decisions from reviewed v1 JSON snapshots."""

import argparse
import json
from pathlib import Path
from time import perf_counter
from core.contracts import Analysis, Observation
from core.validation import normalize_reply
from core.wire import board_from_state
from decision.engine import JsonEngine, ROOT, load_config
from decision.mortal import installed
from presentation.text import caption, view_data, round_text


def main():
    parser = argparse.ArgumentParser(
        description="离线核对 Mortal 本地建议，不读屏，不发送牌局。"
    )
    parser.add_argument("files", type=Path, nargs="*", help="v1 牌局文件，默认测试三份样例")
    args = parser.parse_args()
    if not installed():
        parser.error("请先运行安装Mortal.cmd 并检查 Python 3.12 及依赖。")
    engine = JsonEngine(load_config("mortal"))
    defaults = ["mortal-pon.json", "mortal-cuts.json", "unknown-dealer.json"]
    examples = [ROOT / "examples" / name for name in defaults]
    try:
        start = perf_counter()
        engine.prepare()
        print(f"Mortal 本地预热 {perf_counter()-start:.2f} 秒")
        for path in args.files or examples:
            raw = json.loads(path.read_text("utf-8-sig"))
            board = board_from_state(raw.get("state", raw))
            start = perf_counter()
            reply = normalize_reply(board, engine.decide(board))
            ms = (perf_counter() - start) * 1000
            print(path.name, round_text(board))
            if not reply["ok"]:
                print(reply["message"])
                return 1
            item = view_data(Analysis(Observation(board), reply))
            print(
                "  ",
                caption(item),
                reply["strategy"],
                reply.get("strategyNote", ""),
                f"{ms:.1f} ms",
            )
            if reply["strategy"] != "Mortal 本地":
                return 1
        return 0
    finally:
        engine.close()


if __name__ == "__main__":
    raise SystemExit(main())
