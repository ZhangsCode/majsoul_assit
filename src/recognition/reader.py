"""Assemble a pixel-free board and a client-pixel layout from the same frame."""

import numpy as np
from core.contracts import SEATS, Board, Discard, Layout, Observation, unpack

from .actions import Buttons
from .table import recognize_frame
from .tracking import Timeline, highlighted, valid_source


class TableReader:
    def __init__(self):
        self.buttons = Buttons()
        self.timeline = Timeline()

    def reset(self):
        self.timeline.clear()

    def close(self):
        self.reset()
        self.buttons.close()

    def read(self, frame: np.ndarray, stamp: float) -> Observation:
        try:
            data = recognize_frame(frame)
        except ValueError:
            self.reset()
            return Observation(status="等待清晰牌桌")

        boxes = tuple(tuple(box) for box in data["boxes"])
        hand = unpack(data["hand"])
        size = len(boxes) + 3 * len(data["melds"])
        marks = {}
        last = None
        status = ""
        if size not in (13, 14) or any(w.kind == "meld" and w.seat == 0 for w in data["warnings"]):
            status = "副露待确认"
        elif (
            not boxes
            or len(hand) != len(boxes)
            or len(boxes) != len(data["scores"])
            or min(data["scores"]) < 0.66
            or np.mean(data["scores"]) < 0.765
        ):
            status = "手牌待确认"
        if status:
            self.reset()
        else:
            marks = self.buttons.locate(frame, boxes)
            data["actions"] = list(marks)
            change = self.timeline.update(data, stamp)
            active = set(marks)
            if size == 13 and active.intersection({"吃", "碰", "杠", "荣和"}):
                glow = highlighted(frame, data)
                source = glow or change
                if source and valid_source(hand, source["seat"], source["tile"], active):
                    last = Discard(**source)
                elif "荣和" not in active:
                    status = f"没看清{SEATS[glow['seat']]}刚打的牌" if glow else "没看清谁刚出了牌"
            if active == {"过"}:
                status = "操作待确认"
            if data["choices"]:
                status = "请选择鸣牌组合"

        # Winds come from this frame alone. Neither a manual override nor a
        # previously detected dealer can leak into a new round.
        board = Board(
            hand=data["hand"],
            melds=tuple(data["melds"]),
            concealed_kan=tuple(data["concealedKan"]),
            round=data["round"],
            seat=data["seat"],
            rivers=tuple(data["rivers"]),
            calls=tuple(data["calls"]),
            riichi=tuple(data["riichi"]),
            dora=data["dora"],
            actions=tuple(marks),
            last=last,
            warnings=tuple(data["warnings"]),
        )
        layout = Layout(
            boxes,
            marks,
            tuple(data["scores"]),
            data["enabled"],
            self.buttons.verified if marks else frozenset(),
            data["choices"],
            data["choice_uncertain"] or self.buttons.uncertain,
        )
        return Observation(board, layout, status)
