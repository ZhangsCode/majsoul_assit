"""Run a local adapter against three snapshots without Qt or game access."""

import argparse
import json
from dataclasses import replace

from core.contracts import Board, Discard
from core.validation import normalize_reply

from .engine import JsonEngine, load_config

SAMPLES = {
    "普通舍牌": Board("123m456p789s45m11z1p", round="E", seat="S", dora="4z"),
    "立直选择": Board(
        "234599m234p4s222z2s", round="E", seat="W", dora="3z", actions=("立直", "过")
    ),
    "鸣牌选择": Board(
        "2240m6p23678s",
        melds=("444s",),
        concealed_kan=(False,),
        round="E",
        seat="E",
        rivers=("27z31p", "9m1s8m", "4p42m", "1p1s"),
        calls=("444s", "", "", ""),
        dora="4z",
        actions=("碰", "过"),
        last=Discard(2, "2m"),
    ),
}

# Include the public scoreboard fields so optional models can exercise their
# own strategy here. These are synthetic four-player positions.
SAMPLES = {
    name: replace(
        board,
        hand_number=1,
        remaining=58 if board.melds else 69,
        points=(25000,) * 4,
        riichi_sticks=0,
        honba=0,
        east_only=True,
    )
    for name, board in SAMPLES.items()
}


def main():
    cli = argparse.ArgumentParser(description="对三个固定牌面检查引擎接口，不读取屏幕。")
    cli.add_argument("engine", nargs="?", help="engines.json 中的引擎名，留空使用 active")
    config = load_config(cli.parse_args().engine)
    engine = JsonEngine(config)
    try:
        print(config.label)
        for name, board in SAMPLES.items():
            reply = normalize_reply(board, engine.decide(board))
            print(name, json.dumps(reply, ensure_ascii=False))
    finally:
        engine.close()


if __name__ == "__main__":
    main()
