"""Assemble a pixel-free board and a client-pixel layout from the same frame."""

from dataclasses import replace

import numpy as np
from core.contracts import SEATS, Board, Discard, Layout, Observation, unpack

from .actions import Buttons
from .discards import DiscardMotion, separate_draw
from .history import RoundMemory
from .settlement import read_settlement
from .table import recognize_frame
from .tracking import Timeline, glow_evidence


def _modal(frame):
    """The game's dark dialog and gold button can leave all 13 tiles visible."""
    height, width = frame.shape[:2]
    s = min(height, width * 9 / 16)
    x, y = width // 2, height // 2
    dx, dy = round(s * 0.33), round(s * 0.121)
    panel = frame[y - dy : y + dy : 4, x - dx : x + dx : 4].astype(np.int16)
    if not panel.size:
        return False
    b, g, r = panel.transpose(2, 0, 1)
    if np.mean((b < 93) & (g < 69) & (r < 65) & (b - r > 19)) < 0.76:
        return False
    bw = round(0.126 * s)
    button = frame[y + round(0.121 * s) : y + round(0.17 * s) : 2, x - bw : x + bw : 2].astype(
        np.int16
    )
    if not button.size:
        return False
    b, g, r = button.transpose(2, 0, 1)
    return bool(np.mean((r > 170) & (r - g > 8) & (g - b > 65)) > 0.59)


class TableReader:
    def __init__(self):
        self.buttons = Buttons()
        self.timeline = Timeline()
        self.memory = RoundMemory()

    def reset(self):
        self.memory.clear()
        self.interrupt()

    def interrupt(self):
        self.timeline.clear()

    def close(self):
        self.reset()
        self.buttons.close()

    def read(self, frame: np.ndarray, stamp: float) -> Observation:
        return self.read_clip(frame, stamp, ())

    def read_clip(self, frame: np.ndarray, stamp: float, history) -> Observation:
        if isinstance(frame, np.ndarray) and frame.ndim == 3 and frame.shape[2] == 3:
            target = read_settlement(frame)
            if target:
                self.reset()
                return Observation(status=target.action, settlement=target)
            if _modal(frame):
                self.interrupt()
                return Observation(status="弹窗遮挡牌桌，请手动处理", modal=True)
        try:
            data = (
                recognize_frame(frame, history=history) if history else recognize_frame(frame)
            )
        except ValueError:
            self.interrupt()
            return Observation(status="等待清晰牌桌")

        boxes = tuple(tuple(box) for box in data["boxes"])
        hand = unpack(data["hand"])
        size = len(boxes) + 3 * len(data["melds"])
        marks = {}
        last = None
        status = ""
        if size not in (13, 14) or any(
            w.kind == "meld" and w.seat == 0 for w in data["warnings"]
        ):
            status = "副露待确认"
        elif (
            not boxes
            or len(hand) != len(boxes)
            or len(boxes) != len(data["scores"])
            or min(data["scores"]) < 0.66
            or np.mean(data["scores"]) < 0.765
        ):
            status = "手牌待确认"
        trustworthy_tiles = not status
        if status:
            self.interrupt()
        else:
            marks = self.buttons.locate(frame, boxes)
            data["actions"] = list(marks)
            active = set(marks)
            calling = size == 13 and active.intersection({"吃", "碰", "杠", "荣和"})
            glow, conflict = glow_evidence(frame, data) if calling else (None, False)
            source = self.timeline.update(data, stamp, glow=glow, conflict=conflict)
            if calling:
                if source:
                    last = Discard(**source)
                elif "荣和" not in active:
                    status = (
                        "光圈与末张不一致，等待复核"
                        if conflict
                        else (
                            f"没看清{SEATS[glow['seat']]}刚打的牌"
                            if glow
                            else "没看清谁刚出了牌"
                        )
                    )
            if (
                active == {"过"}
                or (self.buttons.mode == "按钮网格" and self.buttons.uncertain)
                or ("流局" in active and ("过" not in active or self.buttons.uncertain))
            ):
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
            hand_number=data.get("handNumber"),
            remaining=data.get("remaining"),
            points=data.get("points"),
            riichi_sticks=data.get("riichiSticks"),
            honba=data.get("honba"),
            east_only=data.get("eastOnly"),
            call_groups=tuple(tuple(row) for row in data.get("callGroups", ())),
            riichi_at=tuple(data.get("riichiAt", ())),
        )
        # A missed action highlight prevents a decision. It does not erase a
        # clear river observed just before another player claims its last tile.
        if trustworthy_tiles:
            motion = DiscardMotion(frame, history, data) if history else None
            log = self.memory.observe(
                board, stamp, separated=separate_draw(boxes), boxes=boxes, motion=motion
            )
            board = replace(board, history=log)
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
