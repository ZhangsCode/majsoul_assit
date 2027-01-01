"""Public ports. Importing this module needs only the standard library."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Callable, Protocol

if TYPE_CHECKING:
    from numpy import ndarray

SEATS = ("自家", "下家", "对家", "上家")
WINDS = ("E", "S", "W", "N")
ACTIONS = ("吃", "碰", "杠", "过", "立直", "自摸", "荣和", "流局")
PROTOCOL_VERSION = 1
Box = tuple[int, int, int, int]  # client x, y, width, height
Mark = tuple[int, int, int]  # button center x, y, text height
Window = tuple[int, int, int, int, int]  # hwnd, desktop x, y, client width, height
Reply = dict[str, Any]  # JSON values, validated in core.validation before display


def unpack(s: str) -> list[str]:
    """Expand compact notation in physical order, retaining red fives."""
    if not isinstance(s, str) or not re.fullmatch(r"(?:[0-9]+[mps]|[1-7]+z)*", s):
        raise ValueError("无效牌码")
    return [d + suit for digits, suit in re.findall(r"(\d+)([mpsz])", s) for d in digits]


def bonus_faces(indicators):
    """Translate each visible indicator, keeping the wind and dragon cycles apart."""
    labels = set()
    for code in indicators:
        rank, suit = code
        ring = "123456789" if suit != "z" else "1234" if rank in "1234" else "567"
        labels.add(ring[(ring.index(rank.replace("0", "5")) + 1) % len(ring)] + suit)
    return labels


@dataclass(frozen=True, slots=True)
class Discard:
    seat: int
    tile: str


@dataclass(frozen=True, slots=True)
class Issue:
    """Machine-readable uncertainty, never parse UI copy to make a decision."""

    kind: str
    seat: int | None = None
    indices: tuple[int, ...] = ()

    def to_wire(self):
        return {"kind": self.kind, "seat": self.seat, "indices": list(self.indices)}


@dataclass(frozen=True, slots=True)
class RoundEvent:
    """Events sharing a step are simultaneous observations with unknown relative order."""

    step: int
    kind: str
    seat: int
    tiles: str
    source: int | None = None
    taken: str | None = None
    riichi: bool = False
    tsumogiri: bool | None = None
    dora_after_draw: bool | None = None

    def to_wire(self):
        data = {"step": self.step, "kind": self.kind, "seat": self.seat, "tiles": self.tiles}
        if self.kind == "discard":
            data.update(riichi=self.riichi, tsumogiri=self.tsumogiri)
        if self.kind == "call":
            data.update(source=self.source, taken=self.taken)
        if self.dora_after_draw is not None:
            data["doraAfterDraw"] = self.dora_after_draw
        return data


@dataclass(frozen=True, slots=True)
class Opening:
    """The 13 tiles and counters actually seen before the first discard."""

    hand: str
    points: tuple[int, ...]
    sticks: int

    def to_wire(self):
        return {"hand": self.hand, "points": list(self.points), "riichiSticks": self.sticks}


@dataclass(frozen=True, slots=True)
class RoundLog:
    """In-memory history. ordered concerns discards, not missed draws or hand changes."""

    events: tuple[RoundEvent, ...] = ()
    ordered: bool = False
    opening: Opening | None = None

    def to_wire(self):
        data = {"ordered": self.ordered, "events": [e.to_wire() for e in self.events]}
        if self.opening:
            data["opening"] = self.opening.to_wire()
        return data


@dataclass(frozen=True, slots=True)
class Board:
    """Snapshot of visible game information. No pixels or screen coordinates."""

    hand: str
    melds: tuple[str, ...] = ()
    concealed_kan: tuple[bool, ...] = ()
    round: str | None = None
    seat: str | None = None
    rivers: tuple[str, ...] = ("", "", "", "")
    calls: tuple[str, ...] = ("", "", "", "")
    riichi: tuple[bool, ...] = (False, False, False, False)
    dora: str = ""
    actions: tuple[str, ...] = ()
    last: Discard | None = None
    warnings: tuple[Issue, ...] = ()
    hand_number: int | None = None
    remaining: int | None = None
    points: tuple[int, ...] | None = None
    riichi_sticks: int | None = None
    honba: int | None = None
    east_only: bool | None = None
    call_groups: tuple[tuple[str, ...], ...] = ()
    riichi_at: tuple[int | None, ...] = ()
    history: RoundLog | None = None
    # Relative seat and compact group. Both face-down ends must be visible.
    opponent_ankan: tuple[tuple[int, str], ...] = ()

    @property
    def size(self) -> int:
        return len(unpack(self.hand)) + 3 * len(self.melds)

    @property
    def wall_gap(self) -> int | None:
        """0 after a discard, 1 with a draw outstanding, unknown without grouped calls."""
        if self.remaining is None or (not self.call_groups and any(self.calls[1:])):
            return None
        # Chi/pon remove a discard and give the caller a turn without
        # drawing. Each kan consumes one additional live-wall tile.
        kans = sum(
            len(unpack(g)) == 4 for row in (self.call_groups or (self.melds,)) for g in row
        )
        return 70 - self.remaining - sum(len(unpack(r)) for r in self.rivers) - kans

    def to_wire(self) -> dict[str, Any]:
        # Explicit allowlist. New recognition metadata is private by default.
        return {
            "hand": self.hand,
            "melds": list(self.melds),
            "concealedKan": list(self.concealed_kan),
            "round": self.round,
            "seat": self.seat,
            "rivers": list(self.rivers),
            "calls": list(self.calls),
            "riichi": list(self.riichi),
            "dora": self.dora,
            "actions": list(self.actions),
            "last": {"seat": self.last.seat, "tile": self.last.tile} if self.last else None,
            "warnings": [issue.to_wire() for issue in self.warnings],
            "handNumber": self.hand_number,
            "remaining": self.remaining,
            "points": list(self.points) if self.points is not None else None,
            "riichiSticks": self.riichi_sticks,
            "honba": self.honba,
            "eastOnly": self.east_only,
            "callGroups": [list(groups) for groups in self.call_groups],
            "riichiAt": list(self.riichi_at),
            "history": self.history.to_wire() if self.history is not None else None,
            **(
                {"opponentAnkan": [list(pair) for pair in self.opponent_ankan]}
                if self.opponent_ankan
                else {}
            ),
        }


@dataclass(frozen=True, slots=True)
class Choice:
    """One visible row option in the second-stage call menu, in physical order."""

    tiles: tuple[str, ...]
    boxes: tuple[Box, ...]


@dataclass(frozen=True, slots=True)
class Layout:
    boxes: tuple[Box, ...] = ()
    marks: dict[str, Mark] = field(default_factory=dict)
    # Optional for view-only readers. Missing visual evidence never grants a click.
    scores: tuple[float, ...] = ()
    enabled: tuple[bool, ...] = ()
    verified: frozenset[str] = frozenset()
    choices: tuple[Choice, ...] = ()
    uncertain_controls: bool = False


@dataclass(frozen=True, slots=True)
class Settlement:
    """Local, visible end-of-match target. Never part of a decision request."""

    action: str
    point: tuple[int, int]
    # Tiny, blurred sample for detecting transitions between identical buttons.
    page: bytes = field(default=b"", compare=False, repr=False)


@dataclass(frozen=True, slots=True)
class Observation:
    """A nonempty status blocks the engine, even if some fields were read."""

    board: Board | None = None
    layout: Layout = field(default_factory=Layout)
    status: str = ""
    modal: bool = False
    settlement: Settlement | None = None


@dataclass(frozen=True, slots=True)
class Analysis:
    observation: Observation
    reply: Reply
    # Display-only cue supplied by the local executor, never by a child engine.
    selection: Choice | None = None
    continuation: bool = False  # Executor is following a previously submitted decision.
    # Local diagnostics only. Board/engine wire formats and equality stay unchanged.
    timings: tuple[int, int | None] | None = field(default=None, compare=False, repr=False)


class Recognizer(Protocol):
    def read(self, frame: ndarray, stamp: float) -> Observation: ...
    def reset(self) -> None: ...
    def close(self) -> None: ...


class DecisionEngine(Protocol):
    def decide(self, board: Board) -> Reply: ...
    def close(self) -> None: ...


class Presenter(Protocol):
    """Called exclusively on the Qt main thread."""

    def present(self, rect: Window, result: Analysis) -> None: ...
    def clear(self) -> None: ...
    def status(self, title: str, note: str) -> None: ...


class Pointer(Protocol):
    """A local pointer driver. Points are client pixels of the verified window.

    Drivers may expose arrived(rect, point) for a deferred position check.
    The final click must always verify the destination itself.
    """

    def arm(self) -> bool: ...
    def disarm(self) -> None: ...
    def interrupted(self, *, mouse: bool = True) -> bool: ...
    def aim(self, rect: Window, point: tuple[int, int]) -> bool: ...
    def click(self, rect: Window, point: tuple[int, int]) -> bool: ...
    def restore(self) -> None: ...


class Event(Protocol):
    """The part of a Qt signal that desktop composition uses."""

    def connect(self, slot: Callable[..., Any]) -> Any: ...


class Controller(Protocol):
    """Optional execution module, injected into Session as player.

    changed(bool, str) reports mode changes. clicked(str, Analysis) reports a
    submitted action. process() may return a preview for the presenter.
    Optional hold(reason, context_lost=True) cancels pending input without
    changing the user's mode. Older controllers fall back to stop(reason).
    """

    changed: Event
    clicked: Event

    @property
    def active(self) -> bool: ...

    @property
    def busy(self) -> bool: ...

    def arm(self) -> None: ...
    def stop(self, reason: str = ...) -> None: ...
    def review(self, rect: Window | None) -> None: ...
    def process(
        self, rect: Window, result: Analysis, stamp: float, frame: ndarray
    ) -> Analysis: ...
