"""View text only. No Qt, subprocess or recognition imports."""

from core.contracts import SEATS, WINDS, Analysis
from core.mjai import Incomplete, replay


def tile_name(tile):
    digit, suit = tile
    if suit == "z":
        return "东南西北白发中"[int(digit) - 1]
    number = "赤五" if digit == "0" else "一二三四五六七八九"[int(digit) - 1]
    return number + {"m": "万", "p": "筒", "s": "索"}[suit]


def view_data(result: Analysis) -> dict:
    """Join indexes to this frame's layout only in the presentation layer."""
    obs = result.observation
    item = result.reply.copy()
    board = obs.board
    if board is None:
        return item
    item.update(
        round=board.round,
        seat=board.seat,
        handNumber=board.hand_number,
        remaining=board.remaining,
        honba=board.honba,
        riichiSticks=board.riichi_sticks,
    )
    if result.selection is not None and result.selection in obs.layout.choices:
        group = result.selection
        return dict(
            ok=True,
            action="选组合",
            round=board.round,
            seat=board.seat,
            name="、".join(map(tile_name, group.tiles)),
            boxes=group.boxes,
            indices=list(range(len(group.boxes))),
            marks={},
        )
    if not item.get("ok"):
        return item
    item.update(
        boxes=obs.layout.boxes,
        marks=obs.layout.marks,
        meldCount=len(board.melds),
        issue=uncertain(board, item),
    )
    # The generic reason for using rules and the location name describe
    # one failure. Keep its specific location even with details hidden.
    if item.get("strategyNote") == "可见牌待核" and item["issue"]:
        item["strategyNote"] = item["issue"]
    if item.get("tile") and item.get("action") not in ("吃", "碰", "杠"):
        item["name"] = tile_name(item["tile"])
    if item.get("followTile"):
        item["followName"] = tile_name(item["followTile"])
    if board.last and item["action"] in ("过", "吃", "碰", "杠"):
        item["source"] = SEATS[board.last.seat] + "打" + tile_name(board.last.tile)
    return item


def uncertain(data, answer):
    """Name the field under review without implying that all context is missing."""
    issues = []
    labels = {
        "river": "牌河",
        "meld": "副露",
        "redKan": "暗杠赤五",
        "count": "张数",
        "hand": "手牌",
    }
    for warning in data.warnings:
        if warning.kind in labels:
            seat = SEATS[warning.seat] if warning.seat is not None else ""
            location = seat + labels[warning.kind]
            if warning.kind == "river" and len(warning.indices) == 1:
                location += f"第{warning.indices[0] + 1}张"
            issues.append(location)
    if not data.round or not data.seat:
        issues.append("风位")
    unique = list(dict.fromkeys(issues))
    if unique:
        label = "、".join(unique[:2]) + ("等" if len(unique) > 2 else "")
        return label + "待核"
    if answer.get("partial") and answer.get("doraNames") and not issues:
        return "可见牌待核"
    return ""


def caption(item):
    a = item["action"]
    n = item.get("name", "")
    if a == "等待":
        return "等候摸牌"
    if a == "状态":
        return item["message"]
    if a == "过":
        return "跳过 · 不杠" if item.get("declinedKan") else "跳过"
    if a == "流局":
        return "九种九牌 · 流局"
    if item.get("declinedDraw"):
        route = item.get("route", "继续")
        return "跳过 · " + route + "  →  打" + n
    if item.get("declinedKan"):
        return "不杠  →  " + ("立直" if a == "立直" else "") + "打" + n
    if item.get("declinedReach"):
        return "默听  →  打" + n
    if item.get("followName"):
        return a + " " + n + "  →  打" + item["followName"]
    if a == "立直":
        return "立直 · 打" + n
    return a + (" " + n if n else "")


def winds(item):
    table = dict(zip("ESWN", "东南西北"))
    n = item.get("handNumber")
    round_name = table.get(item.get("round"), "？") + ("一二三四"[n - 1] + "局" if n else "场")
    left = item.get("remaining")
    return (
        round_name
        + "  ·  自风"
        + table.get(item.get("seat"), "？")
        + (f"  ·  余 {left}" if left is not None else "")
    )


def scores_text(board):
    return "   ".join(
        f"{seat} {board.points[i]:,}" if board.points is not None else f"{seat} —"
        for i, seat in enumerate(SEATS)
    )


def round_text(board):
    if not board:
        return "等待计分盘"
    n = board.hand_number
    title = ("东南西北"[WINDS.index(board.round)] if board.round else "？") + (
        "一二三四"[n - 1] + "局" if n else "场"
    )
    show = lambda v: "—" if v is None else str(v)
    seat = "东南西北"[WINDS.index(board.seat)] if board.seat else "？"
    return "  ·  ".join(
        (
            title,
            "自风" + seat,
            "余 " + show(board.remaining),
            "供托 " + show(board.riichi_sticks),
            "本场 " + show(board.honba),
        )
    )


def journal_text(board):
    lines = []
    if board.history:
        lines.append("按出牌顺序记录" if board.history.ordered else "仅确认各家内部顺序")
        discards = [e for e in board.history.events if e.kind == "discard"]
        if discards:
            known = sum(e.tsumogiri is not None for e in discards)
            lines.append(
                f"出牌方式已确认 {known}/{len(discards)}    摸＝摸切   手＝手切   ?＝未确认"
            )
        try:
            data = replay(board)
            lines.append(f"MJAI 已核对至当前画面，共 {len(data.events)} 个事件")
        except Incomplete as exc:
            lines.append(f"MJAI 待核   {exc}")
        if board.history.ordered:
            lines.extend(cut_summary(board.history.events))
            recent = [
                SEATS[e.seat] + tile_name(e.tiles)
                for e in board.history.events
                if e.kind == "discard"
            ]
            if recent:
                lines.append("最近弃牌   " + " → ".join(recent[-5:]))
        for i, seat in enumerate(SEATS):
            tiles = [
                tile_name(e.tiles)
                + ("¹" if e.riichi else "")
                + {True: "摸", False: "手", None: "?"}[e.tsumogiri]
                for e in discards
                if e.seat == i
            ]
            lines.append(seat + "   " + (" ".join(tiles[:6]) or "—"))
            for j in range(6, len(tiles), 6):
                lines.append("          " + " ".join(tiles[j : j + 6]))
        if any(e.riichi for e in board.history.events):
            lines.append("¹ 为立直横牌")
        for event in board.history.events:
            if event.kind == "call" and event.source is not None:
                lines.append(
                    SEATS[event.seat]
                    + "鸣了"
                    + SEATS[event.source]
                    + "的"
                    + tile_name(event.taken)
                )
        draws = [tile_name(e.tiles) for e in board.history.events if e.kind == "draw"]
        if draws:
            lines.append("确认的自摸牌   " + " ".join(draws))
    return "\n".join(lines)


def cut_summary(events):
    """A run describes observed discards, never the probability of tenpai."""
    for seat in range(1, 4):
        count = 0
        last = None
        for event in events:
            if event.seat != seat:
                continue
            if event.kind == "discard" and event.tsumogiri is True:
                count += 1
            else:
                count = 0
                last = (
                    event.tiles
                    if event.kind == "discard" and event.tsumogiri is False
                    else None
                )
        if count:
            prefix = f"手切{tile_name(last)}后" if last else ""
            yield f"{SEATS[seat]}   {prefix}连续摸切 {count} 次"


def dora_label(item):
    if "doraNames" not in item:
        return ""
    names = item["doraNames"]
    if not names:
        return "宝牌未确认"
    return "宝牌 " + "、".join(names) + "  ·  持有 " + str(item["doraCount"])


def explanation(item):
    notes = [item.get(k) for k in ("kanReason", "doraReason", "yakuHint")]
    note = "，".join(filter(None, notes)) or item.get("reason", "")
    return "，".join(filter(None, (item.get("source"), note)))


def subtext(item):
    bits = []
    if item.get("shanten", -1) >= 0 and item["action"] != "过":
        n = item["shanten"]
        waits = item.get("waitNames", [])
        ready = "听" + "、".join(waits) if waits and len(waits) <= 3 else "听牌"
        bits += [
            ready if n == 0 else str(n) + " 向听",
            str(item["kinds"]) + " 种 " + str(item["total"]) + " 张",
        ]
    if item.get("risk"):
        bits += ["对立直家 " + item["risk"]]
    if item.get("issue") and item["issue"] != item.get("strategyNote"):
        bits += [item["issue"]]
    return "  ·  ".join(bits)
