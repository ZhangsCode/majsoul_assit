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

    @property
    def size(self) -> int:
        return len(unpack(self.hand)) + 3 * len(self.melds)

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
class Observation:
    """A nonempty status blocks the engine, even if some fields were read."""

    board: Board | None = None
    layout: Layout = field(default_factory=Layout)
    status: str = ""
    modal: bool = False


@dataclass(frozen=True, slots=True)
class Analysis:
    observation: Observation
    reply: Reply
    # Display-only cue supplied by the local executor, never by a child engine.
    selection: Choice | None = None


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
    """A local pointer driver. Points are client pixels of the verified window."""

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
    def process(self, rect: Window, result: Analysis, stamp: float, frame: ndarray) -> Analysis: ...
