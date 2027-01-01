"""Assemble a pixel-free board and a client-pixel layout from the same frame."""

from dataclasses import replace

import numpy as np
from core.contracts import SEATS, Board, Discard, Issue, Layout, Observation, unpack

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
        self.confirmed = None

    def reset(self):
        self.memory.clear()
        self.interrupt()

    def interrupt(self):
        self.timeline.clear()
        self.confirmed = None

    def close(self):
        self.reset()
        self.buttons.close()

    def read(self, frame: np.ndarray, stamp: float) -> Observation:
        return self.read_clip(frame, stamp, ())

    def _confirm_river(self, board, stamp, frame=None, data=None):
        """Corroborate a low-scoring old cell when responding to a fresh discard.

        A pulsing pointer can wash out the previous cell while responding.
        Do not replace the incoming tile. Repair a changed old reading only
        for the lime pointer and an independently observed journal entry.
        A confirmed low-contrast frame never extends the evidence lifetime.
        """
        if not board.warnings:
            # The arrow can completely hide the red centre of 5p. A high
            # scoring 4p would then rewrite a confirmed discard and create
            # a false missed ron. Apply the same strict pointer check.
            if (
                self.confirmed
                and board.last
                and board.last.seat == 3
                and board.actions
                and board.rivers[3] != self.confirmed[1].rivers[3]
            ):
                i = len(unpack(board.rivers[3])) - 2
                if i >= 0:
                    weak = replace(board, warnings=(Issue("river", 3, (i,)),))
                    checked = self._confirm_river(weak, stamp, frame, data)
                    if not checked.warnings:
                        return checked
            self.confirmed = (stamp, board)
            return board
        previous = self.confirmed
        if not previous or not 0 < stamp - previous[0] <= 1.25 or not board.last:
            return board
        if len(board.warnings) != 1 or not board.actions or board.remaining is None:
            return board
        w = board.warnings[0]
        if w.kind != "river" or w.seat != board.last.seat or len(w.indices) != 1:
            return board
        if not 0 <= w.indices[0] < len(unpack(board.rivers[w.seat])) - 1:
            return board
        clear = replace(board, warnings=())
        if clear == previous[1]:
            return clear
        old = previous[1]
        if (
            frame is None
            or not data
            or self.memory.previous != old
            or not self.memory.log.ordered
        ):
            return board
        seat, i = w.seat, w.indices[0]
        now, prior = unpack(board.rivers[seat]), unpack(old.rivers[seat])
        if len(now) != len(prior) or i != len(now) - 2 or now[i] == prior[i]:
            return board
        if not old.last or not self.memory.log.opening or i >= len(self.memory.live[seat]):
            return board
        event = self.memory.log.events[self.memory.live[seat][i]]
        if event.kind != "discard" or event.seat != seat or event.tiles != prior[i]:
            return board
        now[i] = prior[i]
        if now != prior or replace(clear, rivers=old.rivers) != old:
            return board
        if any(r != s for j, (r, s) in enumerate(zip(board.rivers, old.rivers)) if j != seat):
            return board
        boxes = data.get("river_boxes")
        if not boxes or len(boxes[seat]) != len(now) or seat != 3:
            return board
        x, y, width, height = boxes[seat][i]
        cell = frame[y : y + height, x : x + width].astype(np.int16)
        blue, green, red = cell.transpose(2, 0, 1)
        lime = (green > 187) & (green - blue > 30) & (green - red > 1)
        yy, xx = np.where(lime)
        if not 0.025 < lime.mean() < 0.18 or not (
            0.24 * width < np.ptp(xx) < 0.61 * width
            and 0.22 * height < np.ptp(yy) < 0.75 * height
            and 0.18 * width < np.mean(xx) < 0.62 * width
        ):
            return board
        return old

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
        if any(w.kind == "meld" and w.seat == 0 for w in data["warnings"]):
            status = "副露待确认"
        elif size not in (13, 14):
            dealing = (
                size in (4, 8, 12)
                and data.get("remaining") == 69
                and not any(data["calls"])
                and not any(data["rivers"])
            )
            status = "等待发牌" if dealing else "手牌待确认"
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
            opponent_ankan=tuple(data.get("opponentAnkan", ())),
        )
        # A missed action highlight prevents a decision. It does not erase a
        # clear river observed just before another player claims its last tile.
        # A floating combination tray hides our lower river. Its temporary
        # readings must not rewrite the journal before the call resolves.
        if trustworthy_tiles and not data["choices"] and not data["choice_uncertain"]:
            if not status:
                board = self._confirm_river(board, stamp, frame, data)
            motion = DiscardMotion(frame, history, data) if history else None
            board = self.memory.annotate(
                board, stamp, separated=separate_draw(boxes), boxes=boxes, motion=motion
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
