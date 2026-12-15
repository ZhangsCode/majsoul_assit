"""Additional checks for taking a real action, independent of display validity."""

from collections import Counter
from functools import lru_cache
from statistics import median
from math import isfinite

from core.contracts import Analysis, Board, Layout, unpack
from core.validation import normalize_reply, validate_observation

WINS = {"荣和", "自摸"}
CALLS = {"吃", "碰", "杠", "暗杠", "加杠"}
FACES = tuple(d + s for s in "mpsz" for d in ("1234567" if s == "z" else "123456789"))
ORPHANS = frozenset(t for t in FACES if t[1] == "z" or t[0] in "19")


class Wait(Exception):
    """No click is valid on the current frame."""


def need(test, why):
    if not test:
        raise Wait(why)


def base(code):
    return code.replace("0", "5")


@lru_cache(maxsize=4096)
def _sets(tiles):
    if not tiles:
        return True
    a, *rest = tiles
    if tiles.count(a) >= 3 and _sets(tiles[3:]):
        return True
    if a[1] != "z" and int(a[0]) <= 7:
        for n in (1, 2):
            t = str(int(a[0]) + n) + a[1]
            if t not in rest:
                return False
            rest.remove(t)
        return _sets(tuple(rest))
    return False


def complete(hand):
    """Structural check only. The client must separately offer the actual button."""
    cards = sorted(map(base, hand))
    counts = Counter(cards)
    if len(cards) == 14 and (
        len(counts) == 7 and all(n == 2 for n in counts.values()) or counts.keys() == ORPHANS
    ):
        return True
    for t, n in counts.items():
        if n >= 2:
            j = cards.index(t)
            if _sets(tuple(cards[:j] + cards[j + 2 :])):
                return True
    return False


def tenpai(hand, melds):
    fixed = list(map(base, hand + [x for m in melds for x in unpack(m)]))
    return any(fixed.count(t) < 4 and complete(hand + [t]) for t in FACES)


def table(result: Analysis, width: int, height: int):
    """Only a registered four-player table and a reliable physical row qualify."""
    obs = result.observation
    need(not obs.modal, "等待弹窗关闭")
    b, lay = obs.board, obs.layout
    need(b and b.seat and b.round, "等待牌桌和风位")
    need(not obs.status or lay.choices, "等待牌面清晰")
    validate_observation(obs, width, height)
    need(not lay.uncertain_controls, "复核操作区")
    need(len(b.actions) == len(set(b.actions)) and set(b.actions) == lay.verified, "按钮未确认")
    boxes = lay.boxes
    need(
        len(lay.scores) == len(lay.enabled) == len(boxes)
        and boxes
        and all(type(v) is bool for v in lay.enabled),
        "缺少牌面复核",
    )
    need(
        all(isfinite(q) and 0.71 <= q <= 1.01 for q in lay.scores)
        and sum(lay.scores) / len(boxes) >= 0.81,
        "复核手牌",
    )
    cards = unpack(b.hand) + [t for m in b.melds for t in unpack(m)]
    need(
        max(Counter(map(base, cards)).values()) <= 4
        and all(cards.count(t) <= 1 for t in ("0m", "0s", "0p")),
        "手牌张数待核",
    )
    if not WINS.intersection(b.actions):
        need(b.dora and not any(w.kind in {"dora", "count"} for w in b.warnings), "复核宝牌和张数")
    s = min(height, width * 9 / 16)
    need(s >= 450 and 0.59 < (width / 2 - boxes[0][0]) / s < 0.755, "等待标准牌桌")
    low_edge = median(y + h for x, y, w, h in boxes)
    need(abs(low_edge - (height + s) * 0.5) <= 0.075 * s, "检查手牌位置")
    for i, (x, y, w, h) in enumerate(boxes):
        need(
            all(type(z) is int for z in (x, y, w, h))
            and 0.061 * s < w < 0.106 * s
            and 0.09 * s < h < 0.157 * s
            and abs(y + h - low_edge) < 0.063 * s
            and 1.22 < h / w < 1.91,
            "检查手牌位置",
        )
        if i:
            prev = boxes[i - 1]
            need(
                0.063 * s < x - prev[0] < 0.138 * s and x - prev[0] - prev[2] >= -0.01 * s,
                "检查手牌间距",
            )
    marks = list(lay.marks.values())
    for i, (x, y, h) in enumerate(marks):
        need(
            all(type(z) is int for z in (x, y, h))
            and -0.54 * s < x - width / 2 < 0.52 * s
            and 0.173 * s < low_edge - y < 0.36 * s
            and 0.034 * s < h < 0.13 * s
            and h < x < width - h
            and all(abs(x - px) > 0.115 * s and abs(y - py) < 0.072 * s for px, py, _ in marks[:i]),
            "检查按钮位置",
        )
    if "过" in lay.marks:
        need(lay.marks["过"][0] == max(m[0] for m in marks), "检查跳过位置")
    return b, lay


def advice(result, b: Board):
    """Revalidate at the execution boundary, including third-party engines."""
    r = normalize_reply(b, result.reply)
    need(r["ok"], "等待有效建议")
    action = r["action"]
    need(action != "等待", "等候摸牌")
    buttons = set(b.actions)
    hand = unpack(b.hand)
    if buttons & WINS:
        need(buttons & WINS == {action}, "优先确认和牌")
        if action == "自摸":
            need(complete(hand), "复核自摸牌形")
        else:
            ready = complete(hand + [b.last.tile]) if b.last else tenpai(hand, b.melds)
            need(ready, "复核荣和牌形")
    elif action == "过" or action in ("吃", "碰", "杠"):
        need(b.last and buttons <= {"吃", "碰", "杠", "过"} and buttons - {"过"}, "来牌待确认")
        need(
            not any(
                w.kind == "river"
                and w.seat == b.last.seat
                and (not w.indices or len(unpack(b.rivers[w.seat])) - 1 in w.indices)
                for w in b.warnings
            ),
            "复核来牌",
        )
    elif action == "立直":
        rest = hand.copy()
        rest.pop(r["indices"][0])
        need(tenpai(rest, b.melds), "复核立直听口")
    elif action == "打" and buttons:
        need(
            "过" in buttons
            and buttons <= {"过", "立直", "杠"}
            and buttons - {"过"}
            and ("立直" not in buttons or r.get("declinedReach"))
            and ("杠" not in buttons or r.get("declinedKan")),
            "复核跳过理由",
        )
    return r


def hand_target(lay: Layout, i: int):
    need(lay.enabled[i] and lay.scores[i] >= 0.75, "目标牌不可打")
    return lay.boxes[i]


def button_target(lay: Layout, name: str):
    need(name in lay.verified, "等待按钮确认")
    x, y, h = lay.marks[name]
    d = max(8, int(0.42 * h))
    return (x - d, y - d, 2 * d, 2 * d)


def choice_target(lay, keys, width, height):
    matches = []
    s = min(height, width * 9 / 16)
    edge = median(y for x, y, w, h in lay.boxes)
    need(2 <= len(lay.choices) <= 6, "等待组合菜单")
    for option in lay.choices:
        need(len(option.tiles) == len(option.boxes) and 1 <= len(option.tiles) <= 4, "组合不完整")
        for x, y, w, h in option.boxes:
            need(
                all(type(z) is int for z in (x, y, w, h))
                and 0 < x < x + w < width
                and 0 < y < y + h < height
                and 0.045 * s < w < 0.105 * s
                and 0.077 * s < h < 0.16 * s
                and abs(x + w / 2 - width / 2) < 0.59 * s
                and 0.07 * s < edge - y - h / 2 < 0.29 * s,
                "复核组合位置",
            )
        if tuple(sorted(option.tiles)) in keys:
            matches.append(option.boxes[0])
    need(len(matches) == 1, "未确认唯一组合")
    return matches[0]
