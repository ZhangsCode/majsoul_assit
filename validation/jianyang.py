"""Real model and screenshot checks, enabled after the optional local installation."""

from core.contracts import unpack
from decision.engine import load_config
from overlay import build_pipeline
from presentation.text import view_data
from replay import check_values, render
from data import CASES, frame
from sequences import check_sequence, samples, check_dual_dora, check_short_recording

ACTIONS = {
    "chi": "过",
    "meld-wait": "等待",
    "north-dora": "过",
    "decline-kan": "暗杠",
    "riichi": "立直",
    "pass-2m": "过",
    "right-added-kan": "等待",
    "right-chi": "等待",
    "dim-4p": "过",
    "bright-8s": "过",
    "nine-terminals": "流局",
    "right-east": "过",
    "pon-green": "打",
    "late-melds": "等待",
    "double-dora": "打",
    "left-six": "等待",
}


def check_jianyang():
    pipe = build_pipeline(load_config("jianyang"))
    frames = clicks = runs = 0
    try:
        pipe.engine.prepare()
        for name, action in ACTIONS.items():
            pipe.reset()
            image = frame(name)
            result = pipe.process(image, 1)
            runs += 1
            board = result.observation.board
            check_values(CASES[name]["board"], board.to_wire(), ("jianyang", name))
            reply = result.reply
            assert reply.get("ok") and reply["action"] == action, (name, reply)
            if name in ("nine-terminals", "meld-wait"):
                assert reply["strategy"] == "日麻规则" and reply["strategyNote"], (name, reply)
                if name == "meld-wait":
                    assert board.history is None and "牌河" in reply["strategyNote"]
            else:
                assert reply["strategy"] == "JianYangAI" and "predictions" in reply, (name, reply)
            if name == "decline-kan":
                assert reply["tile"] == "9p" and reply["total"] == 8
            if name == "riichi":
                assert reply["tile"] == "5m" and reply["waitNames"] == ["三索"]
            if name == "pon-green":
                assert reply["tile"] == "7m" and reply["waitNames"] == ["二索", "五索"]
            if name == "double-dora":
                assert reply["tile"] == "7z" and reply["indices"] == [9] and reply["doraCount"] == 2
            if name == "late-melds":
                assert len([e for e in board.history.events if e.kind == "discard"]) == 63
            if name == "left-six":
                assert board.history.ordered and len(board.history.events) == 44
                assert reply["total"] == 15 and not reply["partial"], reply
            if name == "dim-4p":
                assert unpack(board.rivers[1])[0] == "1s" and unpack(board.rivers[3])[0] == "1m"
                assert not board.history.ordered
                assert sum(e.kind == "discard" for e in board.history.events) == 57
                assert reply["predictions"] == {
                    "1": ["3p", "5m", "2m"],
                    "2": ["4m", "5m"],
                    "3": ["2m", "5z"],
                }
            second = pipe.process(render(image, view_data(result)), 1.75)
            runs += 1
            assert second.reply == reply, (name, reply, second.reply)
            assert second.observation.board.history == board.history, name
        print(f"OK   JianYangAI / {runs} screenshot and overlay re-read runs", flush=True)
        check_dual_dora(pipe, "7z")
        frames, clicks = check_short_recording(pipe, "7z")
        standard = samples()
        steps = {
            k: standard[k]
            for k in (
                "pass-2m",
                "pon-green",
                "late-melds",
                "north-dora",
                "riichi",
                "meld-wait",
                "abort",
                "orphans",
                "pairs",
                "five-ron",
            )
        }
        steps.update(
            {
                "skip-chi": [(frame("chi"), "过", None)],
                "double-dora": [(frame("double-dora"), "舍牌", "7z")],
                "ankan": [(frame("decline-kan"), "杠", "9p")],
                "dim": [(frame("dim-4p"), "过", None)],
            }
        )
        for width in (1920, 1280, 960):
            for key, items in steps.items():
                clicks += check_sequence(pipe, "jianyang", width, key, items)
                frames += len(items) * 2
            print(f"OK   jianyang / {width}px / {clicks} cumulative Qt clicks", flush=True)
        return runs, frames, clicks
    finally:
        pipe.close()
