"""Round-local visible events. Never use remembered pixels as permission to click."""

from collections import Counter
from dataclasses import replace

from core.contracts import WINDS, Board, Opening, RoundEvent, RoundLog, unpack


def _groups(board, seat):
    if board.call_groups:
        return board.call_groups[seat]
    return board.melds if seat == 0 else ()


def _concealed(board, seat, group):
    if seat:
        return (seat, group) in board.opponent_ankan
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


def _own_cut(drawn_hand, discarded, remaining, motion, boxes):
    """Require the complete multiset, including red fives, to balance."""
    if Counter(drawn_hand) != Counter([*unpack(remaining), discarded]):
        return None
    if drawn_hand[-1] != discarded:
        return False
    if drawn_hand.count(discarded) == 1:
        return True
    return motion.own(drawn_hand, discarded, boxes) if motion is not None else None


def _replacement(old, calls, cards):
    """One verified kan and the exact hand after removing its consumed tiles."""
    if len(calls) != 1:
        return False
    kind, seat, group, source, taken = calls[0]
    used = Counter(unpack(group))
    if seat or used.total() != 4 or len({t.replace("0", "5") for t in used}) != 1:
        return False
    if kind == "call":
        if source is None or taken not in used or old.size != 13:
            return False
        used.subtract([taken])
    else:
        if old.size != 14:
            return False
        for meld in old.melds:
            prev = Counter(unpack(meld))
            if prev.total() == 3 and prev <= used:
                used.subtract(prev)
                break
    return Counter(unpack(old.hand)) == Counter(cards[:-1]) + used


def _identity(b):
    return b.round, b.hand_number, b.seat, b.honba, unpack(b.dora)[0]


def _opening(b, separated):
    if (
        b.remaining is None
        or not 66 <= b.remaining <= 70
        or b.rivers[0]
        or any(b.calls)
        or b.melds
        or any(b.riichi)
        or len(unpack(b.dora)) != 1
        or not b.points
        or b.riichi_sticks is None
        or sum(b.points) + 1000 * b.riichi_sticks != 100000
    ):
        return None
    hand = unpack(b.hand)
    if any(b.rivers):
        # Before our first discard the original thirteen are still visible.
        # Require an uninterrupted prefix from East, no skipped seats or calls.
        # Other players' cut directions stay unknown, even when on their first turn.
        dealer = (-WINDS.index(b.seat)) % 4
        counts = [len(unpack(row)) for row in b.rivers]
        order = _turns(counts, dealer)
        if not order or len(order) > 3 or 0 in order or b.wall_gap not in (0, 1):
            return None
        if b.size == 13:
            return Opening(b.hand, b.points, b.riichi_sticks)
        if b.size == 14 and separated and b.wall_gap == 1 and order[-1] == 3:
            return Opening("".join(hand[:-1]), b.points, b.riichi_sticks)
        return None
    if b.remaining not in (69, 70):
        return None
    if b.size == 13 and (b.seat != "E" or b.remaining == 70):
        return Opening(b.hand, b.points, b.riichi_sticks)
    if b.size == 14 and b.seat == "E" and separated and b.remaining == 69:
        return Opening("".join(hand[:-1]), b.points, b.riichi_sticks)
    return None


def _mark_indicator(old, b, events):
    """An adjacent frame must separate an open kan's reveal and draw."""
    if not old or len(unpack(b.dora)) != len(unpack(old.dora)) + 1:
        return
    kans = [
        i
        for i, e in enumerate(events)
        if e.kind in ("kan", "call") and len(unpack(e.tiles)) == 4
    ]
    if len(kans) != len(unpack(b.dora)) - 1:
        return
    idx = kans[-1]
    kan = events[idx]
    if _concealed(b, kan.seat, kan.tiles):
        return
    # We observed the replacement draw with the old indicators, then the
    # extra indicator and first discard together. By the next clear frame
    # the following player may already have drawn one tile. Require the
    # precise wall delta, the same exposed sets and only the kan owner's
    # discard. Do not assume a reveal order without a pre-reveal draw.
    tail = events[idx + 1 :]
    if (
        kan.seat == 3
        and tail
        and tail[-1].kind == "draw"
        and tail[-1].seat == 0
        and old.size == 13
        and b.size == 14
        and b.wall_gap == 1
    ):
        # Our own next draw, unlike the other players', is explicit.
        tail = tail[:-1]
    if (
        old.wall_gap == 1
        and b.wall_gap in (0, 1)
        and old.remaining - b.remaining == b.wall_gap
        and unpack(b.dora)[:-1] == unpack(old.dora)
        and old.call_groups == b.call_groups
        and old.calls == b.calls
        and old.melds == b.melds
        and old.opponent_ankan == b.opponent_ankan
        and old.concealed_kan == b.concealed_kan
        and tail
        and tail[-1].kind == "discard"
        and tail[-1].seat == kan.seat
        and all(e.kind == "draw" and e.seat == kan.seat for e in tail[:-1])
        and all(
            unpack(b.rivers[s])
            == unpack(old.rivers[s]) + ([tail[-1].tiles] if s == kan.seat else [])
            for s in range(4)
        )
    ):
        events[idx] = replace(kan, dora_after_draw=True)
        return
    if any(e.kind != "draw" for e in events[idx + 1 :]):
        return
    if b.wall_gap == 0 and idx == len(events) - 1:
        events[idx] = replace(kan, dora_after_draw=False)
    elif (
        b.wall_gap == old.wall_gap == 1
        and old.call_groups == b.call_groups
        and old.melds == b.melds
        and old.remaining == b.remaining
    ):
        events[idx] = replace(kan, dora_after_draw=True)


def _turns(counts, first):
    """Only infer interleaving for a proven uninterrupted run."""
    if first is None:
        return None
    order = [(first + i) % 4 for i in range(sum(counts))]
    return order if counts == [order.count(i) for i in range(4)] else None


def _river_correction(old, conflict, current):
    """Isolate one repeated OCR change. Never correct a claimed tile or a meld."""
    if (
        old.calls != conflict.calls
        or old.call_groups != conflict.call_groups
        or old.melds != conflict.melds
        or old.rivers == conflict.rivers
        or not 0 <= old.remaining - conflict.remaining <= 1
        or old.dora != conflict.dora
    ):
        return None
    differences = []
    for seat, (row, new) in enumerate(zip(old.rivers, conflict.rivers)):
        a, b = unpack(row), unpack(new)
        if len(a) != len(b) or unpack(current.rivers[seat])[: len(b)] != b:
            return None
        differences.extend((seat, i, y) for i, (x, y) in enumerate(zip(a, b)) if x != y)
    if len(differences) == 1:
        return differences[0]
    return None


class RoundMemory:
    def __init__(self):
        self.clear()

    def clear(self):
        self.key = None
        self.previous = None
        self.entry_score = None
        self.stamp = None
        self.log = RoundLog()
        self.next_seat = None
        self.conflict = None
        self.live = [[], [], [], []]
        self.draw_hand = None
        self.draw_boxes = ()
        self.pending_motion = None

    def _claimed_reach(self, board, events):
        """Verify the declaration, the actual call and the paid stick independently.

        We may attach after the deal. A reliable earlier scoreboard is enough
        to check a payment, but cannot substitute for an opening hand.
        """
        if not self.entry_score or not board or not board.points or board.riichi_sticks is None:
            return set()
        points, sticks = self.entry_score
        paid = [p - q for p, q in zip(points, board.points)]
        if not all(
            delta in (0, 1000) for delta in paid
        ) or board.riichi_sticks - sticks != paid.count(1000):
            return set()
        return {
            e.seat
            for e, call in zip(events, events[1:])
            if e.kind == "discard"
            and e.riichi
            and paid[e.seat] == 1000
            and call.kind == "call"
            and call.source == e.seat
            and call.taken == e.tiles
        }

    def annotate(self, b, stamp, **evidence):
        """The flag represents a paid reach. Its visible marker can be absent."""
        log = self.observe(b, stamp, **evidence)
        flags = b.riichi
        if log:
            paid = self._claimed_reach(b, log.events)
            if paid:
                flags = tuple(flag or i in paid for i, flag in enumerate(flags))
        elif (
            not b.riichi[0]
            and not b.actions
            and self.previous
            and b.dora
            and _identity(b) == self.key
            and b.remaining is not None
            and self.previous.remaining - 1 <= b.remaining <= self.previous.remaining
            and b.calls == self.previous.calls
            and 0 <= stamp - self.stamp <= 1.25
            and 0 in self._claimed_reach(b, self.log.events)
        ):
            # A passing arm can hide another river for one frame. Only veto
            # our own discard. Never create a prompt or repair the journal.
            flags = (True, *flags[1:])
        return replace(b, history=log, riichi=flags)

    def observe(self, b: Board, stamp: float, *, separated=False, boxes=(), motion=None):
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
        key = _identity(b)
        old = self.previous
        if self.stamp is None or not 0 <= stamp - self.stamp < 90:
            self.clear()
            old = None
        elif key != self.key:
            # In the middle of a hand, corroborate a new reading of the
            # wind / indicator before abandoning all previously seen events.
            if (any(b.rivers) or any(b.calls)) and (
                not self.conflict or _identity(self.conflict) != key
            ):
                self.conflict = b
                return None
            self.clear()
            old = None
        delta = None
        if old is not None and b.remaining <= old.remaining:
            before = unpack(old.dora)
            if unpack(b.dora)[: len(before)] == before:
                delta = _delta(old, b)
        if old is not None and delta is None:
            # A moving arm can hide an entire existing meld for several
            # frames during kakan. No legal in-hand action shrinks a player's
            # exposed group count, or takes a discard without adding a group.
            if b.remaining <= old.remaining and (
                any(len(_groups(b, i)) < len(_groups(old, i)) for i in range(4))
                or (
                    sum(len(unpack(r)) for r in b.rivers)
                    < sum(len(unpack(r)) for r in old.rivers)
                    and b.calls == old.calls
                )
            ):
                self.conflict = None
                return None
            # A one-frame OCR substitution must not rewrite a whole round.
            if (
                not self.conflict
                or _identity(self.conflict) != key
                or b.remaining > self.conflict.remaining
                or unpack(b.dora)[: len(unpack(self.conflict.dora))]
                != unpack(self.conflict.dora)
                or _delta(self.conflict, b) is None
            ):
                self.conflict = b
                return None
            correction = _river_correction(old, self.conflict, b)
            if correction:
                seat, pos, value = correction
                rows = list(self.log.events)
                index = self.live[seat][pos]
                event = rows[index]
                # Physical pocket evidence is independent of the opponent's
                # tile face. Our own cut may have depended on face equality.
                rows[index] = replace(
                    event, tiles=value, tsumogiri=event.tsumogiri if seat else None
                )
                self.log = replace(self.log, events=tuple(rows))
                old = replace(old, rivers=self.conflict.rivers)
                delta = _delta(old, b)
            else:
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
        opening = self.log.opening
        if not opening and not events:
            opening = _opening(b, separated)
        if (
            self.entry_score is None
            and b.points
            and b.riichi_sticks is not None
            and sum(b.points) + 1000 * b.riichi_sticks == 100000
        ):
            self.entry_score = b.points, b.riichi_sticks
        if self.pending_motion and motion and not calls and not sum(counts):
            at, seat, pos, seen = self.pending_motion
            if 0 < stamp - seen < 0.45:
                cut = motion.opponent(seat, len(_groups(b, seat)), pos)
                if cut is not None:
                    events[at] = replace(events[at], tsumogiri=cut)
        self.pending_motion = None
        # Keep event indices for visible tiles. A discarded face may repeat,
        # and the riichi marker can arrive a frame after the discard itself.
        # If the declaration tile was taken, the next discard is also laid
        # sideways. The declaration itself remains on the *claimed* tile.
        moved_reach = self._claimed_reach(b if b.points else old, events)
        for i in range(4):
            self.live[i] = self.live[i][: starts[i]]
            index = b.riichi_at[i] if b.riichi_at else None
            if index is not None and index < len(self.live[i]):
                at = self.live[i][index]
                if not events[at].riichi and i not in moved_reach:
                    events[at] = replace(events[at], riichi=True)
        step = events[-1].step if events else 0
        if calls:
            self.draw_hand = None
            self.draw_boxes = ()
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
            self.draw_hand = None
            self.draw_boxes = ()
            if not calls:
                step += 1
        if order is None:
            if sum(counts):
                self.draw_hand = None
                self.draw_boxes = ()
            order = [s for s in range(4) for _ in range(counts[s])]
            if order and self.next_seat is not None:
                ordered = False
        for seat in order:
            pos = starts[seat]
            if not ambiguous:
                step += 1
            flag = bool(b.riichi_at and b.riichi_at[seat] == pos and seat not in moved_reach)
            self.live[seat].append(len(events))
            tile = rivers[seat][pos]
            cut = None
            if old is not None and not ambiguous:
                previous = events[-1] if events else None
                if (
                    previous
                    and previous.kind == "call"
                    and previous.seat == seat
                    and len(unpack(previous.tiles)) == 3
                ):
                    cut = False
                elif seat in moved_reach:
                    cut = True
                elif (
                    old.riichi[seat]
                    and not flag
                    and old.riichi_at
                    and old.riichi_at[seat] is not None
                ):
                    cut = True
                elif seat == 0 and self.draw_hand and counts[0] == 1 and b.size == 13:
                    cut = _own_cut(
                        self.draw_hand,
                        tile,
                        b.hand,
                        motion if len(order) == 1 and stamp - self.stamp <= 1.1 else None,
                        self.draw_boxes,
                    )
                elif (
                    seat
                    and motion
                    and not calls
                    and len(order) == 1
                    and stamp - self.stamp <= 1.1
                    and (events or any(old.rivers) or any(old.calls))
                ):
                    # The dealer's opening 14 can be auto-sorted together.
                    # The end of that row is not a separated draw.
                    cut = motion.opponent(seat, len(_groups(b, seat)), pos)
                    if cut is None:
                        self.pending_motion = (len(events), seat, pos, stamp)
            if seat == 0:
                self.draw_hand = None
                self.draw_boxes = ()
            events.append(RoundEvent(step, "discard", seat, tile, riichi=flag, tsumogiri=cut))
            starts[seat] += 1
        if order:
            last = b.last.seat if b.last else (None if ambiguous else order[-1])
            self.next_seat = None if last is None else (last + 1) % 4
        if b.size == 14 and b.wall_gap == 1 and not counts[0] and not self.draw_hand:
            cards = unpack(b.hand)
            # The wall can decrement one frame before the separated tile lands.
            before = (
                old
                and old.size == 13
                and old.melds == b.melds
                and cards[:-1] == unpack(old.hand)
            )
            prior = events[-1] if events else None
            after_call = (
                prior
                and prior.kind == "call"
                and prior.seat == 0
                and len(unpack(prior.tiles)) == 3
            )
            normal = (
                before
                and not after_call
                and self.next_seat in (0, None)
                and (b.remaining < old.remaining or (separated and old.wall_gap == 1))
            )
            replacement = (
                old
                and separated
                and not order
                and b.remaining < old.remaining
                and _replacement(old, calls, cards)
            )
            first = (
                opening
                and self.next_seat == 0
                and all(e.kind == "discard" and e.seat for e in events)
                and separated
                and unpack(opening.hand) == cards[:-1]
            )
            if normal or replacement or first:
                self.draw_hand = cards
                self.draw_boxes = tuple(boxes) if separated else ()
                events.append(RoundEvent(step + 1, "draw", 0, cards[-1]))
        _mark_indicator(old, b, events)
        if len(events) > 192:
            self.clear()
            return None
        self.key = key
        self.previous = replace(b, history=None)
        self.stamp = stamp
        self.log = RoundLog(tuple(events), ordered, opening)
        return self.log
