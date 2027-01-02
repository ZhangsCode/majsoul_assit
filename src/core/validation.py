"""Guard the hand-to-marker mapping at both replaceable boundaries."""

from __future__ import annotations

from .contracts import ACTIONS, WINDS, Board, Observation, Reply, unpack

COUNTS = {
    "打": 1,
    "立直": 1,
    "暗杠": 4,
    "加杠": 1,
    "吃": 2,
    "碰": 2,
    "杠": 3,
    "过": 0,
    "等待": 0,
    "自摸": 1,
    "荣和": 0,
    "流局": 0,
}
CALLS = {"吃", "碰", "杠"}


class KuikaeError(ValueError):
    """A legal call followed by a forbidden tile exchange."""


def check_kuikae(called, consumed, discard):
    """Check a validated chi/pon, including a separate post-call prediction."""
    face, taken = _base(discard), _base(called)
    if face == taken:
        if called != discard:
            raise KuikaeError("禁止食替，赤五与普通五不能互换")
        raise KuikaeError("禁止食替，鸣牌后不能立即打同种牌")
    if face[1] == taken[1] and face[1] != "z":
        low, high = sorted((int(face[0]), int(taken[0])))
        if high - low == 3 and sorted(_base(t) for t in consumed) == [
            str(low + 1) + face[1],
            str(low + 2) + face[1],
        ]:
            raise KuikaeError("禁止食替，吃牌后不能换打顺子另一端")


def require(condition):
    if not condition:
        raise ValueError("接口数据不符合约定")


def validate_observation(obs: Observation, width: int, height: int) -> None:
    board = obs.board
    require(board is not None)
    hand = unpack(board.hand)
    require(len(hand) == len(obs.layout.boxes) and board.size in (13, 14))
    require(len(board.melds) == len(board.concealed_kan) <= 4)
    require(all(len(unpack(group)) in (3, 4) for group in board.melds))
    require(
        all(
            type(flag) is bool and (not flag or len(unpack(group)) == 4)
            for flag, group in zip(board.concealed_kan, board.melds)
        )
    )
    require(len(board.rivers) == len(board.calls) == len(board.riichi) == 4)
    require(all(type(flag) is bool for flag in board.riichi))
    require(all(w is None or w in WINDS for w in (board.round, board.seat)))
    require(all(len(unpack(r)) <= 24 for r in board.rivers))
    require(all(len(unpack(m)) <= 16 for m in board.calls))
    require(len(unpack(board.dora)) <= 5)
    for value, lo, hi in (
        (board.hand_number, 1, 4),
        (board.remaining, 0, 70),
        (board.riichi_sticks, 0, 99),
        (board.honba, 0, 99),
    ):
        require(value is None or (type(value) is int and lo <= value <= hi))
    require(board.east_only is None or type(board.east_only) is bool)
    if board.points is not None:
        require(len(board.points) == 4)
        require(all(type(x) is int and 0 <= x <= 100000 and x % 100 == 0 for x in board.points))
        gap = 100000 - sum(board.points)
        require(gap >= 0 and gap % 1000 == 0)
        require(board.riichi_sticks is None or gap == board.riichi_sticks * 1000)
    if board.call_groups:
        require(len(board.call_groups) == 4 and board.call_groups[0] == board.melds)
        for i, groups in enumerate(board.call_groups):
            require(len(groups) <= 4 and all(len(unpack(g)) in (3, 4) for g in groups))
            require(unpack("".join(groups)) == unpack(board.calls[i]))
    for who, group in board.opponent_ankan:
        require(type(who) is int and 1 <= who <= 3 and bool(board.call_groups))
        require(group in board.call_groups[who] and len(unpack(group)) == 4)
        require(len({_base(t) for t in unpack(group)}) == 1)
    if board.riichi_at:
        require(len(board.riichi_at) == 4)
        for i, index in enumerate(board.riichi_at):
            require(
                index is None
                or (
                    board.riichi[i]
                    and type(index) is int
                    and 0 <= index < len(unpack(board.rivers[i]))
                )
            )
    if board.history is not None:
        require(len(board.history.events) <= 192 and type(board.history.ordered) is bool)
        opening = board.history.opening
        if opening is not None:
            require(len(unpack(opening.hand)) == 13 and len(opening.points) == 4)
            require(type(opening.sticks) is int and 0 <= opening.sticks <= 99)
            require(
                all(
                    type(x) is int and 0 <= x <= 100000 and x % 100 == 0 for x in opening.points
                )
            )
            require(sum(opening.points) + 1000 * opening.sticks == 100000)
        last_step = 0
        for event in board.history.events:
            require(type(event.step) is int and event.step >= max(1, last_step))
            last_step = event.step
            require(type(event.seat) is int and 0 <= event.seat < 4)
            require(event.kind in ("draw", "discard", "call", "kan"))
            require(
                len(unpack(event.tiles)) in ((3, 4) if event.kind in ("call", "kan") else (1,))
            )
            require(
                type(event.riichi) is bool and (not event.riichi or event.kind == "discard")
            )
            require(
                event.tsumogiri is None
                or (event.kind == "discard" and type(event.tsumogiri) is bool)
            )
            require(
                event.dora_after_draw is None
                or (
                    type(event.dora_after_draw) is bool
                    and event.kind in ("call", "kan")
                    and len(unpack(event.tiles)) == 4
                )
            )
            require(
                (event.source is None and event.taken is None)
                or (
                    event.kind == "call"
                    and type(event.source) is int
                    and event.source in range(4)
                    and event.source != event.seat
                    and event.taken in unpack(event.tiles)
                )
            )
            require(event.kind != "draw" or event.seat == 0)
    require(set(board.actions) == set(obs.layout.marks) and set(board.actions) <= set(ACTIONS))
    for issue in board.warnings:
        require(issue.kind in {"river", "meld", "dora", "count", "hand", "redKan"})
        if issue.kind in {"river", "meld", "hand", "redKan"}:
            require(type(issue.seat) is int and 0 <= issue.seat <= 3)
        require(all(type(i) is int and i >= 0 for i in issue.indices))
        if issue.kind == "river":
            require(all(i < len(unpack(board.rivers[issue.seat])) for i in issue.indices))
        require(issue.kind != "hand" and not (issue.kind == "meld" and issue.seat == 0))
    if board.last:
        require(board.last.seat in (1, 2, 3))
        require(unpack(board.rivers[board.last.seat])[-1:] == [board.last.tile])
    if board.size == 13 and CALLS.intersection(board.actions) and "荣和" not in board.actions:
        require(board.last is not None)
    for x, y, w, h in obs.layout.boxes:
        require(0 <= x < x + w <= width and 0 <= y < y + h <= height)
    for x, y, h in obs.layout.marks.values():
        require(0 <= x < width and 0 <= y < height and 0 < h <= height)


def _text(value):
    require(
        isinstance(value, str)
        and len(value) <= 96
        and all(c.isprintable() or c == "　" for c in value)
    )
    return value


def _base(code):
    return code.replace("0", "5")


def nine_terminals(board: Board) -> bool:
    """The first uninterrupted draw and at least nine distinct terminal/honor faces."""
    hand = unpack(board.hand)
    return (
        len(hand) == 14
        and not board.melds
        and not any(board.calls)
        and not board.last
        and not board.riichi[0]
        and not board.rivers[0]
        and all(len(unpack(r)) <= 1 for r in board.rivers)
        and len(unpack(board.dora)) <= 1
        and len({t for t in hand if t[1] == "z" or t[0] in "19"}) >= 9
        and {"流局", "过"} <= set(board.actions) <= {"流局", "过", "杠", "立直"}
    )


def _call(board, action, indices, hand, reply):
    last = board.last
    require(last is not None and last.seat in (1, 2, 3))
    consumed = [hand[i] for i in indices]
    group = [_base(t) for t in consumed] + [_base(last.tile)]
    if action == "吃":
        require(last.seat == 3 and len({t[1] for t in group}) == 1 and group[0][1] != "z")
        start, mid, end = sorted(int(t[0]) for t in group)
        require(start + 2 == mid + 1 == end)
    else:
        require(len(set(group)) == 1)
    if action in ("吃", "碰"):
        follow = reply.get("followTile")
        require(follow in [t for i, t in enumerate(hand) if i not in indices])
        check_kuikae(last.tile, consumed, follow)
    else:
        require("followTile" not in reply)


def normalize_reply(board: Board, reply: Reply) -> Reply:
    """Accept the documented JSON subset. Coordinates always come from recognition."""
    require(isinstance(reply, dict) and type(reply.get("ok")) is bool)
    if not reply["ok"]:
        return {"ok": False, "message": _text(reply.get("message")) or "引擎未给出建议"}
    action = reply.get("action")
    require(isinstance(action, str) and action in COUNTS)
    hand = unpack(board.hand)
    buttons = set(board.actions)
    locked_menu = board.riichi[0] and action in ("暗杠", "过")
    require(not board.riichi[0] or locked_menu or action in ("自摸", "荣和"))
    if locked_menu:
        require(
            board.size == 14
            and len(hand) >= 4
            and buttons == {"杠", "过"}
            and not board.last
            and len(board.concealed_kan) == len(board.melds)
            and all(board.concealed_kan)
            and all(
                len(unpack(m)) == 4 and len({_base(t) for t in unpack(m)}) == 1
                for m in board.melds
            )
            and sum(_base(t) == _base(hand[-1]) for t in hand) == 4
            and board.remaining != 0
            and len(unpack(board.dora)) < 5
        )
        if action == "过":
            require(reply.get("declinedKan") is True and not reply.get("tile"))
    if buttons & {"自摸", "荣和"}:
        require(buttons & {"自摸", "荣和"} == {action})
    elif "流局" in buttons:
        require(nine_terminals(board) and action in ("流局", "打", "立直"))
        if action == "打":
            require(reply.get("declinedDraw") is True)
    if locked_menu or action in ("自摸", "打", "暗杠", "加杠", "立直", "流局"):
        require(board.size == 14 and not buttons.intersection({"吃", "碰", "荣和"}))
    else:
        require(board.size == 13)
    if action == "等待":
        require(not buttons)
    elif action != "打":
        require(("杠" if action in ("暗杠", "加杠") else action) in buttons)
    if action == "立直":
        require(all(board.concealed_kan))
        require(board.remaining is None or board.remaining >= 4)
        require(board.points is None or board.points[0] >= 1000)
    if action in CALLS | {"加杠", "暗杠"}:
        require(board.remaining is None or board.remaining > 0)
    if action in ("杠", "加杠", "暗杠"):
        require(len(unpack(board.dora)) < 5)
    if action == "流局":
        require("立直" not in buttons and not reply.get("tile") and reply.get("index") is None)
    indices = reply.get("indices")
    index = reply.get("index")
    if indices is None:
        indices = [] if index is None else [index]
    require(isinstance(indices, list) and len(indices) == COUNTS[action])
    require(all(type(i) is int and 0 <= i < len(hand) for i in indices))
    require(len(set(indices)) == len(indices))
    require(index is None or (type(index) is int and index in indices))
    if action in ("打", "立直", "自摸", "加杠", "暗杠"):
        require(reply.get("tile") in [hand[i] for i in indices])
        if index is not None:
            require(reply["tile"] == hand[index])
    if action == "自摸":
        require(indices == [len(hand) - 1])
    if action == "暗杠":
        require(len({_base(hand[i]) for i in indices}) == 1)
        if locked_menu:
            require(len(hand) - 1 in indices and reply["tile"] == hand[-1])
    if action == "加杠":
        require(
            any(
                [_base(t) for t in unpack(m)] == [_base(hand[indices[0]])] * 3
                for m in board.melds
            )
        )
    if action in CALLS:
        _call(board, action, indices, hand, reply)
        for issue in board.warnings:
            if issue.kind == "river" and issue.seat == board.last.seat:
                require(
                    issue.indices
                    and len(unpack(board.rivers[issue.seat])) - 1 not in issue.indices
                )
    safe = reply.get("safeIndex")
    require(safe is None or (type(safe) is int and 0 <= safe < len(hand)))
    if safe is not None:
        threats = [i for i in (1, 2, 3) if board.riichi[i]]
        require(bool(threats) and action in ("打", "立直"))
        for who in threats:
            unreliable = [w for w in board.warnings if w.kind == "river" and w.seat == who]
            require(
                any(
                    _base(t) == _base(hand[safe])
                    and all(w.indices and j not in w.indices for w in unreliable)
                    for j, t in enumerate(unpack(board.rivers[who]))
                )
            )
    result = {
        "ok": True,
        "action": action,
        "indices": indices,
        "safeIndex": safe,
        "reason": _text(reply.get("reason", "")),
    }
    for key in (
        "tile",
        "followTile",
        "name",
        "followName",
        "safeName",
        "risk",
        "source",
        "doraReason",
        "kanReason",
        "yakuHint",
        "strategy",
        "strategyNote",
    ):
        if key in reply:
            result[key] = _text(reply[key])
    if "predictions" in reply:
        predictions = reply["predictions"]
        require(isinstance(predictions, dict) and set(predictions) <= {"1", "2", "3"})
        for tiles in predictions.values():
            require(isinstance(tiles, list) and len(tiles) <= 7)
            require(all(len(unpack(t)) == 1 for t in tiles))
        result["predictions"] = predictions
    if result.get("tile"):
        require(len(unpack(result["tile"])) == 1)
    if "followTile" in result or "followName" in result:
        require(action in ("吃", "碰"))
    for key in ("partial", "declinedKan", "declinedReach", "declinedDraw"):
        if key in reply:
            require(type(reply[key]) is bool)
            result[key] = reply[key]
    if result.get("declinedReach"):
        require(action == "打" and "立直" in buttons)
    if result.get("declinedKan"):
        require(
            (action in ("打", "立直") or (locked_menu and action == "过")) and "杠" in buttons
        )
    if result.get("declinedDraw"):
        require(action == "打" and nine_terminals(board))
        if "route" in reply:
            require(reply["route"] in ("国士无双", "七对子", "普通型"))
            result["route"] = reply["route"]
    for key, minimum, maximum in (
        ("shanten", -1, 13),
        ("kinds", 0, 34),
        ("total", 0, 136),
        ("doraLoss", 0, 6),
        ("doraCount", 0, 30),
    ):
        if key in reply:
            require(type(reply[key]) is int and minimum <= reply[key] <= maximum)
            result[key] = reply[key]
    if "shanten" in reply:
        require("total" in result and "kinds" in result and result["kinds"] <= result["total"])
    for key, limit in (("doraNames", 5), ("waitNames", 34)):
        if key in reply:
            require(isinstance(reply[key], list) and len(reply[key]) <= limit)
            result[key] = [_text(t) for t in reply[key]]
    if "doraNames" in result:
        require("doraCount" in result)
    return result
