"""Translate exact MJAI actions to local, validated hand indices.

Both backends see only absolute seat ids and checked, single-hand MJAI.
Neither backend may specify an index, a coordinate or a UI label.
"""

from collections import Counter
from dataclasses import dataclass, replace
from itertools import product
from math import isfinite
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
    sampled: bool = False


def paired_cuts(n):
    """Bounded, deterministic local design. No probabilities or fabricated observations.

    Constants cover 00/11. Distinct column numbers differ in at least one
    bit; that row and its complement cover 01/10. Add mixed rows to also
    check interactions between more than two columns. Keep equal marginals.
    """
    if not 7 <= n <= 90:
        raise Unavailable("未知切法数量不符")
    rows = {}
    for shift in range(-1, (n - 1).bit_length()):
        row = tuple(shift >= 0 and bool(i & (1 << shift)) for i in range(n))
        rows[row] = rows[tuple(not v for v in row)] = None
    for mask in (3, 5, 6, 7, 9, 11, 13, 15, 19, 21, 25, 31):
        if len(rows) >= 24:
            break
        row = tuple(bool((mask & i).bit_count() % 2) for i in range(n))
        rows[row] = rows[tuple(not v for v in row)] = None
    return tuple(rows)


def alternatives(board, original, max_unknown=3, *, approximate=False):
    """Validate every selected branch without editing the observed log."""
    log = board.history
    if not log or not log.ordered or not log.opening:
        raise original
    unknown = [
        i for i, e in enumerate(log.events) if e.kind == "discard" and e.tsumogiri is None
    ]
    if not unknown:
        raise original
    sampled = len(unknown) > max_unknown
    if sampled and not approximate:
        raise Unavailable(f"{len(unknown)}张切法待核，超出本地对照范围")
    traces = []
    cases = (
        paired_cuts(len(unknown)) if sampled else product((False, True), repeat=len(unknown))
    )
    for flags in cases:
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
    if sampled:
        note = f"{len(unknown)}张切法待核 · 抽样{len(traces)}组同选"
    return Plan(tuple(traces), note, sampled)


def plan(board: Board, compare=False, *, local=False):
    if board.size == 13 and not board.actions:
        raise Unavailable("等待操作")
    victory = {"自摸", "荣和"}.intersection(board.actions)
    if (board.riichi[0] and not victory) or (victory and not local):
        raise Unavailable("和牌与立直状态核对")
    if board.warnings:
        raise Unavailable("可见牌待核")
    if board.size == 13 and (not board.last or ("过" not in board.actions and not victory)):
        raise Unavailable("等待来牌和响应按钮")
    if board.size == 14 and board.actions and "过" not in board.actions and not victory:
        raise Unavailable("等待操作按钮落位")
    try:
        result = Plan((replay(board),))
    except Incomplete as original:
        if not compare:
            raise
        result = alternatives(board, original, 6 if local else 3, approximate=local)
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


def translate(bot, board, trace, *, scores=None):
    player, events = trace.player_id, trace.events
    last, hand = events[-1], unpack(board.hand)
    action = _action(bot, player, events)
    if scores is not None:
        scores.append(action.get("meta"))
    kind = action["type"]
    buttons = set(board.actions)
    reply = dict(ok=True, indices=[])
    if kind == "hora":
        drawn = last["type"] == "tsumo"
        win = "自摸" if drawn else "荣和"
        need(win in buttons and last["type"] in ("tsumo", "dahai"))
        need(type(action.get("target")) is int and action["target"] == last["actor"])
        need("pai" not in action or action["pai"] == last["pai"])
        reply.update(
            action=win,
            tile=CODES[last["pai"]],
            reason="模型选择和牌",
            indices=[len(hand) - 1] if drawn else [],
        )
    elif kind == "none":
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
            # A successful call on the declaration discard confirms it was
            # not won on. Only the second inference sees the paid stick.
            if len(events) >= 2 and events[-2]["type"] == "reach":
                events += (dict(type="reach_accepted", actor=last["actor"]),)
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


def _robust_discard(answers, scores, *, pon_or_pass=False, declined=()):
    """Minimize worst-case regret between actual neural recommendations.

    Only for the pinned offline v4 backend. Check its exact action mask and
    greedy argmax on every branch, never infer an index from probabilities.
    """

    def require(ok):
        if not ok:
            raise Unavailable("切法假设建议不同")

    require(len(scores) == len(answers) and len(answers) > 1)
    codes = unpack("123456789m123456789p123456789s1234567z0m0p0s")
    # Pinned v4 model: index 41 is pon, index 45 is pass. Only allow the
    # exact two-action mask, with no chi selection or competing win/kan.
    if pon_or_pass:
        codes = [None] * 46
        codes[41], codes[45] = "碰", "过"
    else:
        # Declining kan/reach leaves the same local MJAI event on screen
        # when the buttons disappear. Keep these Q values in the argmax
        # check. Never let an optional action become a discard candidate.
        codes.extend(["立直", None, None, None, None, "杠"])
    candidates = {}
    vectors = []
    mask = None
    for answer, meta in zip(answers, scores):
        require(isinstance(meta, dict))
        bits = meta.get("mask_bits")
        require(type(bits) is int and 0 < bits < (1 << len(codes)))
        if pon_or_pass:
            require(bits == ((1 << 41) | (1 << 45)))
            require(answer["action"] in ("碰", "过"))
            if answer["action"] == "碰":
                require(bool(answer.get("followTile")) and len(answer["indices"]) == 2)
        else:
            require(answer["action"] == "打")
            require(not bits & sum(1 << i for i in range(38, 42)))
            for button, key, i in (("立直", "declinedReach", 37), ("杠", "declinedKan", 42)):
                if declined:
                    require(bool(bits & (1 << i)) == (button in declined))
                    require(bool(answer.get(key)) == (button in declined))
            require(not answer.get("declinedDraw"))
        require(mask is None or mask == bits)
        mask = bits
        values = meta.get("q_values")
        require(isinstance(values, list) and len(values) == bits.bit_count())
        require(meta.get("is_greedy") is True)
        require(all(type(v) in (float, int) and isfinite(v) for v in values))
        vector = dict(zip((t for i, t in enumerate(codes) if bits & (1 << i)), values))
        code = answer["action"] if pon_or_pass else answer["tile"]
        require(
            code in vector and vector[code] == max(values) and values.count(max(values)) == 1
        )
        if pon_or_pass:
            require(abs(values[0] - values[1]) > 1e-6)
        require(code not in candidates or candidates[code] == answer)
        candidates[code] = answer
        vectors.append(vector)
    require(len(candidates) > 1)
    # A candidate must win in at least one branch and be legal in all.
    ranking = sorted((max(max(v.values()) - v[t] for v in vectors), t) for t in candidates)
    require(ranking[1][0] - ranking[0][0] > 1e-6)
    return candidates[ranking[0][1]]


def predict(bot, board, request):
    start = monotonic()
    binary = board.size == 13 and set(board.actions) == {"碰", "过"}
    buttons = set(board.actions)
    optional = "过" in buttons and len(buttons) > 1 and buttons <= {"过", "立直", "杠"}
    robust = getattr(bot, "local", False) and (
        binary or ((not board.actions or optional) and board.size == 14)
    )
    answers, scores = [], []
    for trace in request.traces:
        answer = translate(bot, board, trace, scores=scores if robust else None)
        if answers and answer != answers[0] and not robust:
            raise Unavailable("切法假设建议不同")
        answers.append(answer)
        if len(request.traces) > 1 and monotonic() - start > 0.28:
            raise Unavailable("切法对照超过时限")
    choice, note = answers[0], request.note
    if any(a != choice for a in answers[1:]):
        choice = _robust_discard(
            answers, scores, pon_or_pass=binary, declined=buttons if optional else ()
        )
        text = "碰过评分择优" if binary else "取最大评分损失最小的舍牌"
        if optional:
            text = "均跳过 · 按模型评分选舍牌"
        note = ("抽样" if request.sampled else "") + f"{len(answers)}种切法分歧 · {text}"
    return {"choice": choice, "strategy": bot.label, "strategyNote": note}


def propose(bot, board):
    try:
        return predict(bot, board, plan(board, bot.compare, local=getattr(bot, "local", False)))
    except (Unavailable, Incomplete) as exc:
        return {"delegate": str(exc)}
    except Exception:
        return {"delegate": "模型响应待核"}
