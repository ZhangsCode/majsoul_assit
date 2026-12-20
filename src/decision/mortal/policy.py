"""Translate exact MJAI actions to local, validated hand indices.

Both backends see only absolute seat ids and checked, single-hand MJAI.
Neither backend may specify an index, a coordinate or a UI label.
"""

from collections import Counter
from dataclasses import dataclass, replace
from itertools import product
from time import monotonic

from core.contracts import Board, SEATS, unpack
from core.mjai import Incomplete, Replay, replay, tile
from core.validation import normalize_reply

CODES = {tile(t): t for t in unpack("0123456789m0123456789p0123456789s1234567z")}
CALLS = {"chi": "吃", "pon": "碰", "daiminkan": "杠"}


class Unavailable(ValueError):
    """Only locally authored reasons may be shown to the user."""


def need(condition):
    if not condition:
        raise Unavailable("模型动作与牌面不符")


@dataclass(frozen=True)
class Plan:
    traces: tuple[Replay, ...]
    note: str = ""


def alternatives(board, original):
    """Local only. Validate *every* branch, without editing the observed log."""
    log = board.history
    if not log or not log.ordered or not log.opening:
        raise original
    unknown = [
        i for i, e in enumerate(log.events) if e.kind == "discard" and e.tsumogiri is None
    ]
    if not unknown:
        raise original
    if len(unknown) > 3:
        raise Unavailable(f"{len(unknown)}张切法待核，超出本地对照范围")
    traces = []
    for flags in product((False, True), repeat=len(unknown)):
        events = list(log.events)
        for i, value in zip(unknown, flags):
            events[i] = replace(events[i], tsumogiri=value)
        # This includes validation of the drawn face vs. physical copies for our own cuts.
        traces.append(replay(replace(board, history=replace(log, events=tuple(events)))))
    first = log.events[unknown[0]]
    note = (
        f"第{first.step}步{SEATS[first.seat]}两种切法同选"
        if len(unknown) == 1
        else f"{len(unknown)}张切法待核，{len(traces)}种组合均同选"
    )
    return Plan(tuple(traces), note)


def plan(board: Board, compare=False):
    if board.size == 13 and not board.actions:
        raise Unavailable("等待操作")
    if board.riichi[0] or {"自摸", "荣和"}.intersection(board.actions):
        raise Unavailable("和牌与立直状态核对")
    if board.warnings:
        raise Unavailable("可见牌待核")
    if board.size == 13 and (not board.last or "过" not in board.actions):
        raise Unavailable("等待来牌和响应按钮")
    if board.size == 14 and board.actions and "过" not in board.actions:
        raise Unavailable("等待操作按钮落位")
    try:
        result = Plan((replay(board),))
    except Incomplete as original:
        if not compare:
            raise
        result = alternatives(board, original)
    trace = result.traces[0]
    last = trace.events[-1]
    if board.size == 13:
        need(
            last["type"] == "dahai"
            and last["actor"] == (trace.player_id + board.last.seat) % 4
            and last["pai"] == tile(board.last.tile)
        )
    else:
        need(last["type"] in ("tsumo", "chi", "pon") and last.get("actor") == trace.player_id)
        if last["type"] == "tsumo":
            need(last["pai"] == tile(unpack(board.hand)[-1]))
    return result


def _indices(hand, codes):
    available = list(hand)
    indices = []
    for code in codes:
        i = available.index(code)
        available[i] = None
        indices.append(i)
    return sorted(indices)


def _action(bot, player, events):
    result = bot.react(player, events)
    need(isinstance(result, dict))
    if result.get("type") != "none" or "actor" in result:
        need(type(result.get("actor")) is int and result["actor"] == player)
    return result


def _discard(action, hand, drawn):
    need(action["type"] == "dahai" and type(action.get("tsumogiri")) is bool)
    code = CODES[action["pai"]]
    if action["tsumogiri"]:
        need(drawn and hand[-1] == code)
        return len(hand) - 1, code
    index = hand.index(code)
    need(not drawn or index < len(hand) - 1)
    return index, code


def _no_swap(last, code):
    # If this fresh frame follows an actual call (including one made by
    # the user), also enforce kuikae on the standalone discard response.
    if last["type"] not in ("chi", "pon"):
        return
    called = CODES[last["pai"]].replace("0", "5")
    face = code.replace("0", "5")
    need(face != called)
    if last["type"] == "chi" and face[1] == called[1]:
        mid = sorted(int(CODES[p][0].replace("0", "5")) for p in last["consumed"])
        ranks = sorted((int(called[0]), int(face[0])))
        need(not (ranks[1] - ranks[0] == 3 and mid == [ranks[0] + 1, ranks[0] + 2]))


def translate(bot, board, trace):
    player, events = trace.player_id, trace.events
    last, hand = events[-1], unpack(board.hand)
    action = _action(bot, player, events)
    kind = action["type"]
    buttons = set(board.actions)
    reply = dict(ok=True, indices=[])
    if kind == "none":
        need(board.size == 13 and "过" in buttons)
        reply.update(action="过", reason="模型选择不鸣牌")
    elif kind in ("dahai", "reach"):
        need(board.size == 14)
        reach = kind == "reach"
        if reach:
            need("立直" in buttons and last["type"] == "tsumo")
            echo = dict(type="reach", actor=player)
            action = _action(bot, player, events + (echo,))
        index, code = _discard(action, hand, last["type"] == "tsumo")
        _no_swap(last, code)
        reply.update(
            action="立直" if reach else "打",
            tile=code,
            indices=[index],
            reason=(
                "模型选择立直"
                if reach
                else "模型选择摸切" if action["tsumogiri"] else "模型选择手切"
            ),
            declinedReach=not reach and "立直" in buttons,
            declinedKan="杠" in buttons,
            declinedDraw=not reach and "流局" in buttons,
        )
    elif kind in CALLS:
        need(board.size == 13 and CALLS[kind] in buttons and last["type"] == "dahai")
        need(
            type(action.get("target")) is int
            and action["target"] == last["actor"]
            and action["pai"] == last["pai"]
        )
        raw = action["consumed"]
        need(isinstance(raw, list) and len(raw) == (3 if kind == "daiminkan" else 2))
        used = [CODES[t] for t in raw]
        indices = _indices(hand, used)
        reply.update(action=CALLS[kind], indices=indices, reason="模型选择鸣牌")
        if kind != "daiminkan":
            # Echo only reconstructed fields. Ignore opaque provider metadata.
            echo = dict(
                type=kind,
                actor=player,
                target=last["actor"],
                pai=last["pai"],
                consumed=[tile(t) for t in used],
            )
            kept = [t for i, t in enumerate(hand) if i not in indices]
            # Validate the proposed call before requesting a second prediction.
            for follow in kept:
                try:
                    normalize_reply(board, dict(reply, followTile=follow))
                    break
                except ValueError:
                    continue
            else:
                raise Unavailable("鸣牌组合不合法")
            follow = _action(bot, player, events + (echo,))
            _, reply["followTile"] = _discard(follow, kept, False)
    elif kind in ("ankan", "kakan"):
        need(last["type"] == "tsumo" and "杠" in buttons)
        raw = action["consumed"]
        need(isinstance(raw, list) and len(raw) == (4 if kind == "ankan" else 3))
        used = [CODES[t] for t in raw]
        if kind == "kakan":
            need(any(Counter(unpack(g)) == Counter(used) for g in board.melds))
            used = [CODES[action["pai"]]]
        reply.update(
            action="暗杠" if kind == "ankan" else "加杠",
            tile=used[0],
            indices=_indices(hand, used),
            reason="模型选择开杠补摸",
        )
    elif kind == "ryukyoku":
        need("流局" in buttons)
        reply.update(action="流局", reason="九种九牌，模型选择流局")
    else:
        raise Unavailable("模型动作暂不支持")
    return normalize_reply(board, reply)


def predict(bot, board, request):
    start = monotonic()
    first = None
    for trace in request.traces:
        answer = translate(bot, board, trace)
        if first is not None and answer != first:
            raise Unavailable("切法假设建议不同")
        first = answer
        if len(request.traces) > 1 and monotonic() - start > 0.28:
            raise Unavailable("切法对照超过时限")
    return {"choice": first, "strategy": bot.label, "strategyNote": request.note}


def propose(bot, board):
    try:
        return predict(bot, board, plan(board, bot.compare))
    except (Unavailable, Incomplete) as exc:
        return {"delegate": str(exc)}
    except Exception:
        return {"delegate": "模型响应待核"}
