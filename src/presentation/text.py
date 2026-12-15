"""View text only. No Qt, subprocess or recognition imports."""

from core.contracts import SEATS, Analysis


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
    item.update(round=board.round, seat=board.seat)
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
            issues.append(seat + labels[warning.kind])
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
        return "跳过"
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
    return table.get(item.get("round"), "？") + "场  ·  自风" + table.get(item.get("seat"), "？")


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
    if item.get("issue"):
        bits += [item["issue"]]
    return "  ·  ".join(bits)
