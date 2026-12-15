"""Map visible, ordered faces to JianYangAI's table without a game client."""

from collections import Counter
from types import SimpleNamespace

from core.contracts import WINDS, Board, Discard, Issue, RoundEvent, RoundLog, unpack


def board_from_state(s):
    history = s.get("history")
    log = None
    if history:
        log = RoundLog(
            tuple(
                RoundEvent(
                    e["step"],
                    e["kind"],
                    e["seat"],
                    e["tiles"],
                    e.get("source"),
                    e.get("taken"),
                    e.get("riichi", False),
                )
                for e in history["events"]
            ),
            history["ordered"],
        )
    return Board(
        hand=s["hand"],
        melds=tuple(s["melds"]),
        concealed_kan=tuple(s["concealedKan"]),
        round=s["round"],
        seat=s["seat"],
        rivers=tuple(s["rivers"]),
        calls=tuple(s["calls"]),
        riichi=tuple(s["riichi"]),
        dora=s["dora"],
        actions=tuple(s["actions"]),
        last=Discard(**s["last"]) if s["last"] else None,
        warnings=tuple(
            Issue(w["kind"], w.get("seat"), tuple(w.get("indices", ()))) for w in s["warnings"]
        ),
        hand_number=s.get("handNumber"),
        remaining=s.get("remaining"),
        points=tuple(s["points"]) if s.get("points") else None,
        riichi_sticks=s.get("riichiSticks"),
        honba=s.get("honba"),
        east_only=s.get("eastOnly"),
        call_groups=tuple(tuple(g) for g in s.get("callGroups", ())),
        riichi_at=tuple(s.get("riichiAt", ())),
        history=log,
    )


def face(code):
    return "mpsz".index(code[1]) * 9 + int(code[0].replace("0", "5")) - 1


def code(i):
    return str(i % 9 + 1) + "mpsz"[i // 9]


class TileIds:
    """134 and 135 can represent distinct physical tiles. 16, 52 and 88 are red."""

    def __init__(self):
        self.used = set()

    def take(self, tile):
        first = face(tile) * 4
        for item in range(first, first + 4):
            if (item in (16, 52, 88)) == tile.startswith("0") and item not in self.used:
                self.used.add(item)
                return item
        raise ValueError("牌张数量或赤五有冲突")

    def group(self, text):
        return [self.take(t) for t in unpack(text)]


def classes(jy):
    class Opponent(jy.OppPlayer):
        # No Tenhou profile is available on a screenshot. With an unknown level,
        # use the most conservative of the upstream model's vote thresholds.
        level_dict = {**jy.OppPlayer.level_dict, "": min(jy.OppPlayer.level_dict.values())}

        @property
        def is_valid(self):
            # No hand-vs-draw discard flag is ever fabricated.
            return bool(self.discard136 and self.prios_history)

    class Player(jy.MLAI):
        @property
        def is_all_last(self):
            return self.game_table.last_hand

        @property
        def current_rank(self):
            # Upstream 0 is last and 3 is first. Earlier starting seats win ties.
            t = self.game_table
            east = (t.dealer_seat - t.round_number) % 4
            order = sorted(range(4), key=lambda i: (-t.scores[i], (i - east) % 4))
            return 3 - order.index(0)

    return Player, Opponent


def restore_discards(board, table, rivers, called):
    """Keep a claimed discard in its former owner's history, but count it only once."""
    events = board.history.events if board.history else ()
    for seat in range(4):
        player = table.get_player(seat)
        entries = [(i, e) for i, e in enumerate(events) if e.seat == seat and e.kind == "discard"]
        history = [e for _, e in entries]
        # Use the event index, not the step. Multiple discards by one player
        # can share a step if a capture starts partway through a hand.
        live = [e.tiles for i, e in entries if i not in called]
        if history and live == unpack(board.rivers[seat]):
            ids = iter(rivers[seat])
            player.discard136 = [called[i] if i in called else next(ids) for i, _ in entries]
        else:
            player.discard136 = list(rivers[seat])
        if board.riichi[seat]:
            player.reach_status = True
            pos = board.riichi_at[seat] if board.riichi_at else None
            player.reach_time = (pos + 1) if pos is not None else len(player.discard136)
            # Only subsequent confirmed discards are safe against this threat.
            if seat and board.history and board.history.ordered:
                reach = next((e for e in history if e.riichi), None)
                if reach:
                    player.reach_time = history.index(reach) + 1
                    player.safe_tiles = [
                        face(e.tiles)
                        for e in events
                        if e.kind == "discard" and e.step > reach.step
                    ]


def claim_ids(board, seat, group, ids, called):
    if not board.history:
        return None, None
    events = board.history.events
    for event in events:
        if event.kind != "call" or event.source is None or event.seat != seat:
            continue
        current = unpack(group)
        original = unpack(event.tiles)
        upgraded = (
            len(current) == 4
            and len(original) == 3
            and len({face(t) for t in current}) == 1
            and Counter(original) <= Counter(current)
        )
        if (not upgraded and Counter(original) != Counter(current)) or event.taken not in current:
            continue
        before = [
            i
            for i, e in enumerate(events)
            if e.step < event.step and e.kind == "discard" and e.seat == event.source
        ]
        if not before or events[before[-1]].tiles != event.taken:
            continue
        key = before[-1]
        if key not in called:
            called[key] = ids[unpack(group).index(event.taken)]
            return event.source, called[key]
    return None, None


class ForecastMemory:
    """Retain at most one estimate per observed opponent discard, never per frame."""

    def __init__(self):
        self.key = None
        self.events = ()
        self.remaining = 70
        self.previous = {}

    def update(self, board, table, bot):
        key = (board.round, board.hand_number, board.seat, board.honba, unpack(board.dora)[0])
        events = board.history.events if board.history else ()
        if (
            not events
            or self.key != key
            or events[: len(self.events)] != self.events
            or board.remaining > self.remaining
        ):
            self.previous.clear()
        self.key, self.events, self.remaining = key, events, board.remaining
        forecasts = {}
        for seat in (1, 2, 3):
            opponent = table.get_player(seat)
            faces = tuple(opponent.discard34)
            if not faces:
                self.previous.pop(seat, None)
                continue
            old, votes = self.previous.get(seat, ((), ()))
            if faces == old:
                opponent.prios_history = list(votes[:-1])
            elif faces[:-1] == old:
                opponent.prios_history = list(votes[-3:])
            # If several turns went unobserved, restart with this reading.
            # The upstream 1 / .72 / .44 / .16 weighting is applied by OppPlayer.
            bot.handle_opponent_discard(seat)
            self.previous[seat] = faces, tuple(opponent.prios_history)
            forecasts[seat] = [code(k) for k in opponent.waiting_prediction]
        return forecasts


class Position:
    def __init__(self, board, strategy):
        self.board = board
        self.messages = []
        self.agent = bot = strategy.player(strategy.model)
        self.table = table = strategy.table(
            bot, strategy.opponent, SimpleNamespace(drawer=None, both_log=self.messages.append)
        )
        table.aka_dora = table.open_tanyao = True
        alloc = TileIds()
        dealer = (-WINDS.index(board.seat)) % 4
        index = 4 * WINDS.index(board.round) + board.hand_number - 1
        table.last_hand = index >= 7 or (board.east_only is True and index >= 3)
        table.init_round(
            index,
            board.honba,
            board.riichi_sticks,
            alloc.group(board.dora),
            dealer,
            [v // 100 for v in board.points],
        )
        table.count_remaining_tiles = board.remaining
        self.hand = unpack(board.hand)
        self.ids = alloc.group(board.hand)
        bot.init_hand(sorted(self.ids))
        if board.size == 14:
            bot.last_draw = self.ids[-1]
        groups = board.call_groups or (board.melds, (), (), ())
        self.rivers = [alloc.group(row) for row in board.rivers]
        called = {}
        meld = strategy.meld
        for seat in range(4):
            player = table.get_player(seat)
            for item in self.rivers[seat]:
                table.revealed_tiles[item // 4] += 1
            if Counter(unpack("".join(groups[seat]))) != Counter(unpack(board.calls[seat])):
                raise ValueError("副露分组未确认")
            for j, group in enumerate(groups[seat]):
                tiles = alloc.group(group)
                kind = (
                    meld.KAN
                    if len(tiles) == 4
                    else meld.PON if tiles[0] // 4 == tiles[1] // 4 else meld.CHI
                )
                closed = (not seat and board.concealed_kan[j]) or (
                    seat != 0 and board.riichi[seat]
                )
                source, taken = claim_ids(board, seat, group, tiles, called)
                player.meld136.append(meld(kind, sorted(tiles), not closed, taken, source, seat))
                for item in tiles:
                    table.revealed_tiles[item // 4] += 1
        restore_discards(board, table, self.rivers, called)
        self.incoming = None
        if board.last:
            if unpack(board.rivers[board.last.seat])[-1:] != [board.last.tile]:
                raise ValueError("来牌待核")
            self.incoming = self.rivers[board.last.seat][-1]
        self.forecasts = strategy.memory.update(board, table, bot)

    def tile(self, tile_id):
        return self.hand[self.ids.index(tile_id)]
