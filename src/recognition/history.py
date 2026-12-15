"""Round-local visible events. Never use remembered pixels as permission to click."""

from collections import Counter
from dataclasses import replace

from core.contracts import WINDS, Board, RoundEvent, RoundLog, unpack


def _groups(board, seat):
    if board.call_groups:
        return board.call_groups[seat]
    return board.melds if seat == 0 else ()


def _concealed(board, seat, group):
    return bool(
        seat == 0
        and len(unpack(group)) == 4
        and group in board.melds
        and board.concealed_kan[board.melds.index(group)]
    )


def _can_take(caller, source, tile, group):
    faces = unpack(group)
    # A chow can only use the preceding player's tile. A red five cannot
    # stand in for a different physical five removed from a river.
    return (
        source != caller
        and tile in faces
        and (len({t.replace("0", "5") for t in faces}) == 1 or source == (caller - 1) % 4)
    )


def _delta(old, new):
    """Accept a tail taken into a new meld. An edited earlier tile is not a new discard."""
    changes, upgrades = [], []
    for i in range(4):
        prev, groups = Counter(_groups(old, i)), Counter(_groups(new, i))
        added = list((groups - prev).elements())
        for before in (prev - groups).elements():
            base = [t.replace("0", "5") for t in unpack(before)]
            after = next(
                (
                    g
                    for g in added
                    if len(unpack(g)) == 4
                    and [t.replace("0", "5") for t in unpack(g)] == [base[0]] * 4
                    and base == [base[0]] * 3
                ),
                None,
            )
            if not after:
                return None
            added.remove(after)
            upgrades.append((i, after))
        changes.extend((i, g) for g in added)
    starts, removed = [], []
    for i in range(4):
        a, b = unpack(old.rivers[i]), unpack(new.rivers[i])
        if b[: len(a)] != a:
            if not a or b[: len(a) - 1] != a[:-1]:
                return None
            removed.append((i, a[-1]))
            a.pop()
        starts.append(len(a))
    calls = []
    for i, group in changes:
        closed = _concealed(new, i, group)
        matches = [(s, t) for s, t in removed if _can_take(i, s, t, group)]
        if len(matches) == 1 and sum(_can_take(j, *matches[0], g) for j, g in changes) > 1:
            # Multiple new sets could have consumed the same tail.
            return None
        if len(matches) == 1 and not closed:
            source, tile = matches[0]
            removed.remove(matches[0])
        else:
            source, tile = None, None
        calls.append(("kan" if closed else "call", i, group, source, tile))
    if removed:
        return None
    calls.extend(("kan", i, group, None, None) for i, group in upgrades)
    return starts, calls


def _turns(counts, first):
    """Only infer interleaving for a proven uninterrupted run."""
    if first is None:
        return None
    order = [(first + i) % 4 for i in range(sum(counts))]
    return order if counts == [order.count(i) for i in range(4)] else None


class RoundMemory:
    def __init__(self):
        self.clear()

    def clear(self):
        self.key = None
        self.previous = None
        self.stamp = None
        self.log = RoundLog()
        self.next_seat = None
        self.conflict = None
        self.live = [[], [], [], []]

    def observe(self, b: Board, stamp: float):
        # The entire identity must be visible. An interrupted frame is omitted,
        # never repaired with a remembered seat, hand or indicator.
        if (
            b.warnings
            or not b.round
            or not b.seat
            or b.hand_number is None
            or b.honba is None
            or b.remaining is None
            or not b.dora
            or b.wall_gap not in (0, 1)
        ):
            return None
        key = b.round, b.hand_number, b.seat, b.honba, unpack(b.dora)[0]
        old = self.previous
        if key != self.key or self.stamp is None or not 0 <= stamp - self.stamp < 90:
            self.clear()
            old = None
        delta = None
        if old is not None and b.remaining <= old.remaining:
            before = unpack(old.dora)
            if unpack(b.dora)[: len(before)] == before:
                delta = _delta(old, b)
        if old is not None and delta is None:
            # A one-frame OCR substitution must not rewrite a whole round.
            if (
                not self.conflict
                or b.remaining > self.conflict.remaining
                or unpack(b.dora)[: len(unpack(self.conflict.dora))] != unpack(self.conflict.dora)
                or _delta(self.conflict, b) is None
            ):
                self.conflict = b
                return None
            self.clear()
            old = None
        self.conflict = None
        if old is None:
            starts = [0] * 4
            calls = [
                ("kan" if _concealed(b, i, g) else "call", i, g, None, None)
                for i in range(4)
                for g in _groups(b, i)
            ]
            self.next_seat = (-WINDS.index(b.seat)) % 4
            ordered = not calls
        else:
            starts, calls = delta
            ordered = self.log.ordered
        rivers = [unpack(row) for row in b.rivers]
        counts = [len(rivers[i]) - starts[i] for i in range(4)]
        if b.last:
            ordered &= b.wall_gap == 0
        elif b.size == 14:
            ordered &= b.wall_gap == 1
        events = list(self.log.events)
        # Keep event indices for visible tiles. A discarded face may repeat,
        # and the riichi marker can arrive a frame after the discard itself.
        for i in range(4):
            self.live[i] = self.live[i][: starts[i]]
            index = b.riichi_at[i] if b.riichi_at else None
            if index is not None and index < len(self.live[i]):
                at = self.live[i][index]
                if not events[at].riichi:
                    events[at] = replace(events[at], riichi=True)
        step = events[-1].step if events else 0
        if calls:
            step += 1
            events.extend(RoundEvent(step, *c) for c in calls)
            known = (
                old is not None
                and len(calls) == 1
                and (calls[0][3] is not None or calls[0][0] == "kan")
            )
            if known and calls[0][3] is not None and self.next_seat is not None:
                ordered &= (calls[0][3] + 1) % 4 == self.next_seat
            self.next_seat = calls[0][1] if known else None
            ordered &= known
        order = _turns(counts, self.next_seat)
        if order and b.last and order[-1] != b.last.seat:
            order = None
        ambiguous = order is None and (sum(counts) > 1 or bool(calls))
        if ambiguous:
            # Per-player order is known. A shared step explicitly carries no
            # relative ordering across players, even though it is a JSON array.
            ordered = False
            if not calls:
                step += 1
        if order is None:
            order = [s for s in range(4) for _ in range(counts[s])]
            if order and self.next_seat is not None:
                ordered = False
        for seat in order:
            pos = starts[seat]
            if not ambiguous:
                step += 1
            flag = bool(b.riichi_at and b.riichi_at[seat] == pos)
            self.live[seat].append(len(events))
            events.append(RoundEvent(step, "discard", seat, rivers[seat][pos], riichi=flag))
            starts[seat] += 1
        if order:
            last = b.last.seat if b.last else (None if ambiguous else order[-1])
            self.next_seat = None if last is None else (last + 1) % 4
        if old and old.size == 13 and b.size == 14 and not counts[0] and old.melds == b.melds:
            cards = unpack(b.hand)
            if cards[:-1] == unpack(old.hand) and b.remaining < old.remaining:
                events.append(RoundEvent(step + 1, "draw", 0, cards[-1]))
        if len(events) > 192:
            self.clear()
            return None
        self.key = key
        self.previous = replace(b, history=None)
        self.stamp = stamp
        self.log = RoundLog(tuple(events), ordered)
        return self.log
