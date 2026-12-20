"""Emit a checked, single-hand MJAI prefix from a v1 Board JSON file."""

import argparse
import json
from pathlib import Path
import sys

from core.mjai import compare_cuts, replay
from core.wire import board_from_state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--compare-cuts",
        action="store_true",
        help="以一份带假设标签的 JSON 对照唯一缺失的他家出牌方式",
    )
    parser.add_argument(
        "path",
        type=Path,
        nargs="?",
        default=Path(__file__).resolve().parents[1] / "examples" / "observed-round.json",
    )
    args = parser.parse_args()
    try:
        raw = json.loads(args.path.read_text("utf-8-sig"))
        if not isinstance(raw, dict):
            raise ValueError("应为一份牌局快照")
        if "state" in raw and raw.get("version") != 1:
            raise ValueError("需要 v1 牌局数据")
        board = board_from_state(raw.get("state", raw))
        if args.compare_cuts:
            pair = compare_cuts(board)
            print(
                json.dumps(
                    dict(
                        diagnostic_only=True,
                        unknown_step=pair.step,
                        relative_seat=pair.seat,
                        player_id=pair.hand_cut.player_id,
                        if_hand_cut=pair.hand_cut.events,
                        if_draw_cut=pair.draw_cut.events,
                    ),
                    separators=(",", ":"),
                )
            )
            return 0
        data = replay(board)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as exc:
        print(f"MJAI 待核   {exc}", file=sys.stderr)
        return 1
    print(f"player_id={data.player_id}   events={len(data.events)}", file=sys.stderr)
    for event in data.events:
        print(json.dumps(event, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
