"""Pure four-player, single-hand MJAI replay. No subprocesses, pixels or model.

Rebuild from the current immutable log. An earlier reach marker or motion label
may have been resolved late. Never append a correction to an already sent stream.
"""

from collections import Counter
from dataclasses import dataclass, replace

from .contracts import Board, SEATS, WINDS, unpack


class Incomplete(ValueError):
    """The observed events cannot be published as a complete MJAI prefix."""


def _need(ok, why):
    if not ok:
        raise Incomplete(why)


def tile(code):
    _need(len(unpack(code)) == 1, "单张牌码有误")
    if code.endswith("z"):
        return "ESWNPFC"[int(code[0]) - 1]
    return "5" + code[1] + "r" if code.startswith("0") else code


def _base(t):
    return t.replace("0", "5")


def _meld(tiles):
    return tuple(sorted(tiles))


def _tile_pool(board):
    """Only count each physical tile once, including after a claim."""
    visible = unpack(board.hand + board.dora + "".join(board.rivers) + "".join(board.calls))
    counts = Counter(visible)
    _need(max(Counter(map(_base, visible)).values(), default=0) <= 4, "可见牌超过四张")
    for suit in "mps":
        _need(counts["0" + suit] <= 1 and counts["5" + suit] <= 3, "赤五与普通五数量待核")


@dataclass(frozen=True)
class Replay:
    player_id: int
    events: tuple[dict, ...]


@dataclass(frozen=True)
class CutAlternatives:
    """Diagnostic pair, never substitute either trace for an observation."""

    step: int
    seat: int
    hand_cut: Replay
    draw_cut: Replay


def compare_cuts(board: Board) -> CutAlternatives:
    """Check both hypotheses only if exactly one opposing cut is unknown.

    A local adapter can compare two independent model runs. An unobserved
    opening, an ambiguous source or any other missing evidence blocks both.
    """
    log = board.history
    _need(log is not None, "缺少逐巡记录")
    missing = [
        (i, e) for i, e in enumerate(log.events) if e.kind == "discard" and e.tsumogiri is None
    ]
    _need(len(missing) == 1 and missing[0][1].seat != 0, "仅支持一张他家弃牌方式不明的对照")
    index, cut = missing[0]

    def check(value):
        events = (*log.events[:index], replace(cut, tsumogiri=value), *log.events[index + 1 :])
        return replay(replace(board, history=replace(log, events=events)))

    return CutAlternatives(cut.step, cut.seat, check(False), check(True))


def replay(board: Board) -> Replay:
    """Checked MJAI prefix through the latest observation, or a Chinese reason.

    Actor IDs are fixed relative to the original East, not to the local player.
    A visible cut is the evidence for the preceding hidden opponent draw.
    """
    log = board.history
    _need(log and not board.warnings, "等待清晰的逐巡记录")
    _need(log.opening, "缺少起手 13 张或开局点棒")
    _need(log.ordered, "各家出牌先后待核")
    _need(
        board.round in WINDS
        and board.seat in WINDS
        and board.hand_number in range(1, 5)
        and board.honba is not None
        and board.dora,
        "局号、场风或宝牌指示待核",
    )
    _need(
        board.points
        and len(board.points) == 4
        and board.riichi_sticks is not None
        and board.wall_gap in (0, 1)
        and 0 <= board.remaining <= 70,
        "点棒或余牌待核",
    )
    _need(
        len(board.rivers) == len(board.calls) == len(board.riichi) == 4
        and board.size in (13, 14),
        "当前手牌或座位不符",
    )
    _need(
        not board.call_groups
        or (
            len(board.call_groups) == 4
            and board.call_groups[0] == board.melds
            and all(
                unpack("".join(g)) == unpack(row)
                for g, row in zip(board.call_groups, board.calls)
            )
        ),
        "当前副露分组不符",
    )
    _tile_pool(board)
    start = log.opening
    hand = Counter(unpack(start.hand))
    _need(
        hand.total() == 13
        and len(start.points) == 4
        and sum(start.points) + 1000 * start.sticks == 100000,
        "起手或开局点棒不符",
    )
    oya = board.hand_number - 1
    player = (oya + WINDS.index(board.seat)) % 4

    def actor(seat):
        return (player + seat) % 4

    tehais = [["?"] * 13 for _ in range(4)]
    tehais[player] = [tile(t) for t in unpack(start.hand)]
    markers = unpack(board.dora)
    result = [
        dict(type="start_game"),
        dict(
            type="start_kyoku",
            bakaze=board.round,
            dora_marker=tile(markers[0]),
            kyoku=board.hand_number,
            honba=board.honba,
            kyotaku=start.sticks,
            oya=oya,
            scores=[start.points[(i - player) % 4] for i in range(4)],
            tehais=tehais,
        ),
    ]
    rivers = [[] for _ in range(4)]
    melds = [[] for _ in range(4)]
    reached = set()
    pending_reach = None
    turn = (-player + oya) % 4
    phase = "draw"
    drawn = last = None
    draws = 0
    marker_index = 1
    delayed = None

    def spend(tiles):
        _need(Counter(tiles) <= hand, "自家手牌消耗不符")
        hand.subtract(tiles)

    for step, e in enumerate(log.events, 1):
        _need(
            type(e.seat) is int and e.step == step and e.seat in range(4), "逐巡步号或座位待核"
        )
        _need(
            type(e.riichi) is bool
            and (e.kind == "discard" or (not e.riichi and e.tsumogiri is None)),
            "立直或摸切标记不符",
        )
        _need(e.dora_after_draw is None or type(e.dora_after_draw) is bool, "翻宝时点不符")
        s, group = e.seat, unpack(e.tiles)
        who = actor(s)
        if e.kind == "call":
            _need(
                type(e.source) is int
                and e.taken in group
                and s != e.source
                and last == (e.source, e.taken)
                and s not in reached,
                "鸣牌来源或被鸣牌待核",
            )
            used = group.copy()
            used.remove(e.taken)
            same = len(set(map(_base, group))) == 1
            if same:
                _need(len(group) in (3, 4), "碰杠张数不符")
                kind = "pon" if len(group) == 3 else "daiminkan"
            else:
                _need(
                    len(group) == 3
                    and e.source == (s - 1) % 4
                    and len({c[1] for c in group}) == 1
                    and group[0][1] != "z",
                    "吃牌方向或花色不符",
                )
                nums = sorted(int(_base(t)[0]) for t in group)
                _need(nums == [nums[0], nums[0] + 1, nums[0] + 2], "吃牌组合不符")
                kind = "chi"
            if not s:
                spend(used)
            rivers[e.source].pop()
            melds[s].append(_meld(group))
            result.append(
                dict(
                    type=kind,
                    actor=who,
                    target=actor(e.source),
                    pai=tile(e.taken),
                    consumed=list(map(tile, used)),
                )
            )
            turn, phase, last = s, "draw" if kind == "daiminkan" else "called", None
        else:
            _need(s == turn, "出牌轮次不符")
            if s != 0 and phase == "draw":
                result.append(dict(type="tsumo", actor=who, pai="?"))
                if delayed:
                    result.append(delayed)
                    delayed = None
                draws += 1
                phase = "discard"
            last = None
            if e.kind == "draw":
                _need(s == 0 and len(group) == 1 and phase == "draw", "摸牌顺序不符")
                drawn = group[0]
                hand[drawn] += 1
                draws += 1
                result.append(dict(type="tsumo", actor=who, pai=tile(drawn)))
                if delayed:
                    result.append(delayed)
                    delayed = None
                phase = "discard"
                continue
            if e.kind == "discard":
                _need(phase in ("called", "discard") and len(group) == 1, "缺少自家摸牌")
                t = group[0]
                _need(type(e.tsumogiri) is bool, f"第 {step} 步{SEATS[s]}手切或摸切待核")
                _need(not e.tsumogiri or phase != "called", "吃碰后不能摸切")
                _need(s not in reached or e.tsumogiri, "立直后出牌不符")
                if s == 0:
                    _need(
                        (t == drawn if e.tsumogiri else hand[t] > int(drawn == t)),
                        "自家摸切与手牌不符",
                    )
                    spend([t])
                if e.riichi:
                    _need(
                        s not in reached
                        and start.points[s] >= 1000
                        and (
                            not melds[s]
                            or (s == 0 and all(board.concealed_kan))
                            or (
                                s != 0
                                and all(
                                    any(
                                        who == s and _meld(unpack(g)) == m
                                        for who, g in board.opponent_ankan
                                    )
                                    for m in melds[s]
                                )
                            )
                        ),
                        "立直宣言不符",
                    )
                    result.append(dict(type="reach", actor=who))
                result.append(dict(type="dahai", actor=who, pai=tile(t), tsumogiri=e.tsumogiri))
                if e.riichi:
                    # The response to a declaration is on dahai, *before*
                    # reach_accepted. The client may already show payment.
                    paid = start.points[s] - board.points[s] == 1000
                    offered = (
                        s != 0
                        and board.last is not None
                        and step == len(log.events)
                        and board.last.seat == s
                        and board.last.tile == t
                        and board.riichi[s]
                        and bool(board.actions)
                    )
                    if offered:
                        pending_reach = s
                    else:
                        _need(paid, "等待立直扣点确认")
                        result.append(dict(type="reach_accepted", actor=who))
                    if paid:
                        reached.add(s)
                rivers[s].append(t)
                turn, phase, drawn, last = (s + 1) % 4, "draw", None, (s, t)
                continue
            _need(
                e.kind == "kan"
                and phase == "discard"
                and len(group) == 4
                and len(set(map(_base, group))) == 1,
                "杠牌或杠前摸牌待核",
            )
            pon = next(
                (m for m in melds[s] if len(m) == 3 and Counter(m) <= Counter(group)), None
            )
            if pon:
                added = list((Counter(group) - Counter(pon)).elements())
                if not s:
                    spend(added)
                melds[s].remove(pon)
                result.append(
                    dict(
                        type="kakan",
                        actor=who,
                        pai=tile(added[0]),
                        consumed=list(map(tile, pon)),
                    )
                )
            else:
                _need(
                    (
                        (s, e.tiles) in board.opponent_ankan
                        if s
                        else any(
                            closed and _meld(unpack(g)) == _meld(group)
                            for g, closed in zip(board.melds, board.concealed_kan)
                        )
                    ),
                    "暗杠来源待核",
                )
                if not s:
                    spend(group)
                result.append(dict(type="ankan", actor=who, consumed=list(map(tile, group))))
            melds[s].append(_meld(group))
            phase, drawn = "draw", None
        # A delayed marker belongs just after the replacement draw, and
        # before the next discard. Do not guess simultaneous observations.
        if len(group) == 4:
            _need(marker_index < len(markers), "杠宝牌指示待核")
            concealed = result[-1]["type"] == "ankan"
            _need(concealed or e.dora_after_draw is not None, "明杠或加杠翻宝时点待核")
            marker = dict(type="dora", dora_marker=tile(markers[marker_index]))
            if not concealed and e.dora_after_draw:
                delayed = marker
            else:
                result.append(marker)
            marker_index += 1

    _need(marker_index == len(markers), "宝牌指示与杠数不符")
    _need(hand == Counter(unpack(board.hand)), "当前手牌与逐巡记录不符")
    _need(rivers == [unpack(row) for row in board.rivers], "当前牌河与逐巡记录不符")
    groups = board.call_groups or (board.melds, (), (), ())
    _need(
        (board.call_groups or not any(board.calls[1:]))
        and all(
            Counter(map(_meld, map(unpack, row))) == Counter(melds[i])
            for i, row in enumerate(groups)
        ),
        "当前副露与逐巡记录不符",
    )
    _need(
        all(
            not flag or i in reached or i == pending_reach
            for i, flag in enumerate(board.riichi)
        )
        and tuple(p - 1000 * (i in reached) for i, p in enumerate(start.points)) == board.points
        and start.sticks + len(reached) == board.riichi_sticks,
        "立直、扣点与供托不符",
    )
    if draws + 1 == 70 - board.remaining and turn != 0 and phase == "draw" and not board.last:
        result.append(dict(type="tsumo", actor=actor(turn), pai="?"))
        if delayed:
            result.append(delayed)
            delayed = None
        draws += 1
    _need(not delayed and draws == 70 - board.remaining, "缺少摸牌或余牌变化尚未落位")
    if board.last:
        _need(last == (board.last.seat, board.last.tile), "响应对象与末张不符")
    return Replay(player, tuple(result))
