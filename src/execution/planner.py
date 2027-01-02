"""Pure, frame-driven state machine. Only an acknowledged click advances a plan."""

from collections import Counter
from dataclasses import dataclass, replace
from statistics import median

from core.contracts import Analysis, Board, Box, Settlement, unpack
from recognition.settlement import AGAIN, MATCH, OFFLINE, RESUME

from .guards import (
    CALLS,
    ROUND_END,
    Wait,
    advice,
    base,
    button_target,
    choice_target,
    hand_target,
    need,
    table,
)

CONFIRM_MIN = 0.14
CONFIRM_MAX = 1.05
TRANSITION_LIMIT = 4.5
SELECT_MIN = 0.16
SELECT_MAX = 1.65


def group_keys(board):
    return Counter(
        (tuple(sorted(unpack(m))), c) for m, c in zip(board.melds, board.concealed_kan)
    )


@dataclass(frozen=True, slots=True)
class Move:
    """Validated intent, captured before a menu can hide the original advice."""

    before: Board
    action: str
    indices: tuple[int, ...]
    tile: str = ""
    follow: str = ""
    strategy: str = ""

    @property
    def used(self):
        hand = unpack(self.before.hand)
        return tuple(sorted(hand[i] for i in self.indices))

    @property
    def rest(self):
        return [t for i, t in enumerate(unpack(self.before.hand)) if i not in self.indices]

    def choices(self):
        used = self.used
        keys = {used}
        if self.action in ("吃", "碰", "杠"):
            keys.add(tuple(sorted((*used, self.before.last.tile))))
        if self.action in ("杠", "暗杠", "加杠"):
            # A second kan menu may display individual representatives.
            keys.add((self.tile or used[0],))
            if self.action == "加杠":
                for m in self.before.melds:
                    g = unpack(m)
                    if len(g) == 3 and all(base(t) == base(self.tile) for t in g):
                        keys.add(tuple(sorted(g + [self.tile])))
        return keys

    def after_call(self, b):
        """Check the new meld, the rest of the hand and the replacement draw."""
        groups = group_keys(self.before)
        used = self.used
        if self.action == "加杠":
            for key in list(groups):
                g, concealed = key
                if len(g) == 3 and not concealed and all(base(t) == base(self.tile) for t in g):
                    groups[key] -= 1
                    used += g
                    break
        elif self.action in ("吃", "碰", "杠"):
            used += (self.before.last.tile,)
        groups[tuple(sorted(used)), self.action == "暗杠"] += 1
        if group_keys(b) != groups or b.size != 14:
            return False
        actual = Counter(unpack(b.hand))
        rest = Counter(self.rest)
        return rest == actual if self.follow else rest <= actual


@dataclass(frozen=True, slots=True)
class Step:
    move: Move
    kind: str  # hand, button, choice
    box: Box
    label: str
    index: int | None = None
    confirm: bool = False
    selection_state: tuple = ()
    retry: bool = False
    retry_eligible: bool = True

    @property
    def point(self):
        x, y, w, h = self.box
        # The upper part stays inside both a resting and a raised hand tile.
        return x + w // 2, y + round(h * (0.43 if self.kind == "hand" else 0.5))

    @property
    def key(self):
        m = self.move
        b = m.before
        # The client asks for a combination, not which of two identical
        # copies to consume. Retain red fives and physical discard indices.
        call = self.kind == "button" and m.action in ("吃", "碰", "杠")
        return (
            self.kind,
            self.confirm,
            self.retry_eligible,
            self.selection_state,
            self.label,
            self.index,
            m.action,
            m.strategy if self.kind == "hand" else "",
            m.used if call else m.indices,
            m.tile,
            m.follow,
            b.hand,
            b.melds,
            b.concealed_kan,
            b.round,
            b.seat,
            b.hand_number,
            b.honba,
            b.dora,
            b.last,
            tuple(sorted(b.actions)),
            b.riichi,
            b.rivers,
            b.calls,
        )


@dataclass(slots=True)
class Pending:
    step: Step
    started: float
    can_confirm: bool = False
    timer: int | None = None
    can_retry: bool = False


def same_page(a, b):
    """Ignore sparkles and moving numbers on the same results page."""
    if a.action != b.action or len(a.page) != len(b.page):
        return False
    if not a.page:
        return True
    changed = sum(abs(x - y) > 24 for x, y in zip(a.page, b.page))
    return changed < 0.075 * len(a.page)


@dataclass(frozen=True, slots=True)
class SettlementStep:
    target: Settlement
    kind = "settlement"
    confirm = False

    @property
    def point(self):
        return self.target.point

    @property
    def label(self):
        return self.target.action

    @property
    def key(self):
        return self.kind, self.label

    def matches(self, target, height):
        return bool(
            target
            and same_page(self.target, target)
            and all(
                abs(x - y) <= max(3, round(height * 0.008))
                for x, y in zip(self.point, target.point)
            )
        )


class Planner:
    def __init__(self):
        self.reset()

    def reset(self):
        self.pending = None
        self.previous = None
        self.offered = None
        self.current = None
        self.last_sent = None
        self.last_discard = None
        self.last_page = None
        self.resume_count = 0
        self.resume_at = None
        self.page_candidate = None
        self.note = "等待清晰牌桌"

    def interrupt(self, note, *, uncertain=None):
        """Forget a stale sequence but remember the last possibly submitted event."""
        if isinstance(uncertain, SettlementStep):
            self.last_page = uncertain.target
            if self.last_page.action == RESUME:
                self.resume_count = 2
        elif uncertain is not None:
            self.last_sent = self._event(uncertain)
            self.last_discard = None
        self.pending = None
        self.cancel_offer(note)

    def cancel_offer(self, note, *, invalidate_selection=False):
        if invalidate_selection and self.pending:
            self.pending.can_confirm = False
        self.previous = None
        self.page_candidate = None
        self.offered = None
        self.current = None
        self.note = note

    def sent(self, step: Step | SettlementStep, now: float):
        if step is not self.offered:
            raise ValueError("点击已失效")
        if isinstance(step, SettlementStep):
            self.last_page = step.target
            if step.label == RESUME:
                self.resume_count += 1
                self.resume_at = now
                self.cancel_offer("已点我回了，等待牌桌恢复")
                return
            self.cancel_offer("已点" + step.label + "，等待翻页")
            return
        if step.confirm:
            if (
                not self.pending
                or not (self.pending.can_retry if step.retry else self.pending.can_confirm)
                or self.pending.step.move != step.move
            ):
                raise ValueError("选牌已失效")
            # Preserve the first press deadline and permanently consume the token.
            self.pending.can_confirm = False
            self.pending.can_retry = False
        else:
            self.pending = Pending(step, now, step.kind == "hand")
            self.pending.can_retry = bool(
                step.kind == "hand"
                and step.retry_eligible
                and step.move.action == "打"
                and not step.move.before.actions
                and not step.move.before.melds
                and step.move.before.history
                and step.move.before.history.ordered
                and step.move.before.history.opening
                and step.move.before.wall_gap == 1
            )
        self.last_sent = self._event(step)
        self.last_discard = step.move if step.kind == "hand" else None
        note = (
            "已确认出牌，等待读回" if step.confirm else "已点" + step.label + "，等待牌面变化"
        )
        self.cancel_offer(note)

    @staticmethod
    def _selection_state(result, lay):
        # The engine can prefer a different copy after a riichi/call menu.
        # Keep its exact advice and the legal tiles for the original press.
        return (lay.enabled, result.reply.get("tile"), tuple(result.reply.get("indices", ())))

    def _selection(self, result, b, lay, stamp, clear):
        """Only a newly raised tile that persists *off hover* permits a second press."""
        p = self.pending
        if not p or not p.can_confirm:
            return None
        old = p.step
        i, move = old.index, old.move
        age = stamp - p.started
        if age < SELECT_MIN:
            return None
        if (
            not clear
            or age > SELECT_MAX
            # Bookkeeping can catch up after a call without changing a
            # single visible tile. All visible board fields must agree.
            or replace(move.before, history=None) != replace(b, history=None)
            or b.size != 14
            or b.actions
            or b.riichi[0]
            or lay.choices
            or not result.reply.get("ok")
            or result.reply.get("action") != "打"
            or old.selection_state != self._selection_state(result, lay)
        ):
            p.can_confirm = False
            return None
        box = hand_target(lay, i)
        x, y, w, h = box
        ox, oy, ow, oh = old.box
        # Two cards can remain after four melds, so use the other tiles as the baseline.
        rest = [r[1] for j, r in enumerate(lay.boxes) if j != i]
        if (
            not rest
            or max(rest) - min(rest) > oh * 0.09
            or abs(median(rest) - oy) > oh * 0.065
            or max(abs(x - ox), abs(w - ow), abs(h - oh)) > max(2, 0.055 * ow)
            or unpack(b.hand)[i] != move.tile
        ):
            p.can_confirm = False
            return None
        if not 0.21 * oh < oy - y < 0.43 * oh:
            # One early frame may still show the press animation. Only
            # two later, stable raised frames can ever authorize a tap.
            if age > 0.45 or not 0 <= oy - y <= 0.21 * oh or self.previous:
                p.can_confirm = False
            return None
        return replace(old, box=box, confirm=True)

    def _retry_flat(self, result, b, lay, stamp, clear, timer):
        """One additional press only if a live countdown advances on the same turn."""
        p = self.pending
        if not p or not p.can_retry or stamp - p.started < 1.0:
            return None
        step = p.step
        if (
            not clear
            or b != step.move.before
            or b.warnings
            or b.actions
            or b.riichi[0]
            or not all(lay.enabled)
            or lay.choices
            or not result.reply.get("ok")
            or result.reply.get("action") != "打"
            or self._selection_state(result, lay) != step.selection_state
            or result.reply.get("strategy", "") != step.move.strategy
            or unpack(b.hand)[step.index] != step.move.tile
            or abs(median(box[1] for box in lay.boxes) - step.box[1]) > 2
            or any(abs(box[1] - step.box[1]) > 2 for box in lay.boxes)
            or any(abs(a - c) > 2 for a, c in zip(step.box, hand_target(lay, step.index)))
        ):
            p.can_retry = False
            return None
        if timer is None:
            return None
        if p.timer is None:
            p.timer = timer
        if stamp - p.started < 2.3 or (p.timer ^ timer).bit_count() < 140:
            return None
        return replace(step, confirm=True, retry=True, label="补点舍牌")

    @staticmethod
    def _event(step):
        # A transient missing button, a different engine opinion, or a single
        # spurious 13-tile read must not grant a second press on the same event.
        b = step.move.before
        source = (b.last, b.rivers[b.last.seat]) if b.last else None
        return (step.kind, b.hand, b.melds, b.round, b.seat, b.rivers[0], source)

    def _claimed_and_redrawn(self, b):
        """Two identical hands can be separate turns when the discard was claimed."""
        move = self.last_discard
        if not move or not b.history or b.size != 14 or b.actions or b.warnings:
            return False
        old = move.before
        if (
            not old.history
            or b.hand != old.hand
            or b.melds != old.melds
            or b.rivers[0] != old.rivers[0]
            or b.calls[1:] == old.calls[1:]
            or old.remaining is None
            or b.remaining is None
            or b.remaining >= old.remaining
            or b.wall_gap != 1
            or (b.round, b.seat, b.hand_number, b.honba)
            != (old.round, old.seat, old.hand_number, old.honba)
            or unpack(b.dora)[:1] != unpack(old.dora)[:1]
        ):
            return False
        n = len(old.history.events)
        if b.history.events[:n] != old.history.events:
            return False
        events = b.history.events[n:]
        if not events or (events[-1].kind, events[-1].seat, events[-1].tiles) != (
            "draw",
            0,
            move.tile,
        ):
            return False
        # The previous physical discard must be in a new, attributed opposing meld.
        for i, e in enumerate(events):
            if e.kind != "discard" or e.seat != 0:
                continue
            return e.tiles == move.tile and any(
                c.kind == "call"
                and c.source == 0
                and c.taken == move.tile
                and c.seat != 0
                and c.step > e.step
                and c.step < events[-1].step
                and b.call_groups
                and c.tiles in b.call_groups[c.seat]
                and b.calls[c.seat] != old.calls[c.seat]
                for c in events[i + 1 :]
            )
        return False

    def _ordinary(self, result, b, lay):
        need(not lay.choices, "组合需要手选")
        r = advice(result, b)
        act, indices = r["action"], tuple(r["indices"])
        move = Move(
            b, act, indices, r.get("tile", ""), r.get("followTile", ""), r.get("strategy", "")
        )
        if act == "打" and not b.actions:
            i = indices[0]
            # A newly armed assistant must not guess the context of a darkened
            # post-call or riichi selection. Our own pending step handles it.
            need(all(lay.enabled), "等待可打手牌")
            return Step(move, "hand", hand_target(lay, i), "舍牌", i)
        key = {"打": "过", "加杠": "杠", "暗杠": "杠"}.get(act, act)
        return Step(move, "button", button_target(lay, key), key)

    def _next(self, result, b, lay, width, height):
        if not self.pending:
            return self._ordinary(result, b, lay)
        step = self.pending.step
        m = step.move
        old = m.before
        same_winds = (old.round, old.seat, old.hand_number, old.honba) == (
            b.round,
            b.seat,
            b.hand_number,
            b.honba,
        )
        same_hand = b.hand == old.hand and group_keys(old) == group_keys(b)
        if old.riichi[0] and m.action in ("暗杠", "过") and same_winds:
            # The declaration tile can be hidden during the animation. A missing
            # flag must not turn a locked draw into a free choice of discard.
            need(b.riichi[0] or result.reply.get("action") in ("自摸", "荣和"), "复核立直状态")
        if m.action in ROUND_END:
            need(
                not same_hand
                and (
                    not ROUND_END.intersection(b.actions)
                    or ("流局" in b.actions and not b.rivers[0] and not b.melds)
                )
                and (not same_winds or sum(len(unpack(r)) for r in b.rivers) <= 3),
                "等待下一局",
            )
        elif m.action == "打" and step.kind == "hand":
            # An animation or a noisy new label must not unlock the same draw.
            river = unpack(b.rivers[0])
            old_river = unpack(old.rivers[0])
            recorded = (
                len(river) > len(old_river)
                and river[: len(old_river)] == old_river
                and river[len(old_river)] == m.tile
            )
            taken = (
                b.size == 13
                and Counter(unpack(b.hand)) == Counter(m.rest)
                and group_keys(old) == group_keys(b)
            )
            need(taken or recorded or self._claimed_and_redrawn(b), "等待舍牌生效")
        elif m.action == "过":
            need(not b.actions or b.last != old.last or not same_hand, "等待跳过生效")
        elif m.action in ("打", "立直"):
            # After riichi, or declining riichi/kan, choose the original tile.
            if (
                m.action == "立直"
                and same_winds
                and b.riichi[0]
                and b.size == 13
                and Counter(unpack(b.hand)) == Counter(m.rest)
                and group_keys(old) == group_keys(b)
            ):
                # A single legal discard may have been committed by the client.
                self.pending = None
                return self._ordinary(result, b, lay)
            need(
                same_winds
                and same_hand
                and not b.actions
                and not lay.choices
                and not b.riichi[0],
                "等候选牌",
            )
            need(result.reply.get("ok") and result.reply.get("action") == "打", "等待舍牌复核")
            i = m.indices[0]
            if m.action == "打" and result.reply.get("tile") != m.tile:
                # A rule-engine veto on riichi can disappear after passing.
                # A different discard is a fresh decision, never a retry of
                # the old plan. Require an unchanged, fully identified draw.
                need(
                    step.label == "过"
                    and set(old.actions) <= {"过", "立直", "杠"}
                    and m.strategy
                    and result.reply.get("strategy")
                    and b.hand_number is not None
                    and b.honba is not None
                    and b.remaining is not None
                    and not b.warnings
                    and replace(b, actions=old.actions, history=old.history) == old,
                    "前后建议不同",
                )
                return replace(self._ordinary(result, b, lay), retry_eligible=False)
            # A pass hides the optional buttons but preserves the strategy
            # behind the discard. A real reach selection must never retry
            # flat, nor may a different copy or engine inherit that right.
            eligible = (
                m.action == "打"
                and bool(m.strategy)
                and set(old.actions) <= {"过", "杠", "立直"}
                and result.reply.get("strategy") == m.strategy
                and tuple(result.reply.get("indices", ())) == (i,)
                and result.reply.get("tile") == m.tile
            )
            return Step(
                Move(b, "打", (i,), m.tile, strategy=m.strategy),
                "hand",
                hand_target(lay, i),
                "舍牌",
                i,
                retry_eligible=eligible,
            )
        elif m.action in CALLS:
            need(same_winds, "复核鸣牌后的风位")
            if lay.choices and step.kind == "button":
                need(same_hand and not (set(b.actions) - {"过"}), "复核组合菜单")
                box = choice_target(lay, m.choices(), width, height)
                return Step(m, "choice", box, "组合")
            need(not lay.choices and m.after_call(b), "等待鸣牌或补摸")
            if m.follow:
                need(
                    not b.actions
                    and not b.riichi[0]
                    and result.reply.get("ok")
                    and result.reply.get("action") == "打",
                    "等待鸣牌后选牌",
                )
                hand = unpack(b.hand)
                valid = [i for i, t in enumerate(hand) if t == m.follow and lay.enabled[i]]
                need(valid, "鸣牌后目标不可打")
                i = valid[-1]
                return Step(
                    Move(b, "打", (i,), m.follow), "hand", hand_target(lay, i), "舍牌", i
                )
        else:
            raise Wait("等待牌面变化")
        self.pending = None
        return self._ordinary(result, b, lay)

    def _settlement(self, target, size, stamp):
        previous = self.page_candidate
        self.pending = self.last_sent = self.last_discard = None
        self.cancel_offer("复核" + target.action)
        if self.last_page and self.last_page.action == OFFLINE:
            self.note = "已确认下线，等待手动回桌"
            return None
        if target.action == RESUME:
            # A short press can flash without actually closing this notice.
            # Permit one fresh, separately verified attempt on the same dialog.
            if self.resume_count >= 2:
                self.note = "离开提示仍在，请手动确认"
                return None
            if self.resume_at is not None and stamp - self.resume_at < 2:
                self.note = "等待牌桌恢复"
                return None
        elif self.last_page and target.action != OFFLINE:
            if self.last_page.action == MATCH:
                self.note = "等待新对局"
                return None
            if self.last_page.action == AGAIN and target.action != MATCH:
                self.note = "等待续局确认框"
                return None
            if same_page(self.last_page, target):
                self.note = "已操作，等待翻页"
                return None
        if previous:
            step, old_size, old_stamp = previous
            if (
                old_size == size
                and CONFIRM_MIN <= stamp - old_stamp <= CONFIRM_MAX
                and step.matches(target, size[1])
            ):
                self.offered = SettlementStep(target)
                self.note = "正在核对" + target.action
                return self.offered
        self.page_candidate = SettlementStep(target), size, stamp
        return None

    def observe(self, result: Analysis, size, stamp: float, *, pointer_clear=False, timer=None):
        """Offer at most one step after two fresh, agreeing, distinct frames."""
        obs = result.observation
        if obs.settlement and not obs.modal and obs.board is None:
            return self._settlement(obs.settlement, size, stamp)
        self.page_candidate = None
        if self.pending:
            age = stamp - self.pending.started
            if age < 0:
                self.cancel_offer("等待新画面", invalidate_selection=True)
                return None
            # The amber overtime counter may appear only after three seconds.
            # Keep a bounded confirmation token through two digit changes.
            limit = (
                7.0
                if self.pending.can_retry
                and self.pending.timer is not None
                and timer is not None
                else TRANSITION_LIMIT
            )
            if age > limit and self.pending.step.move.action not in ROUND_END:
                self.interrupt("上一步未确认，复核当前牌桌")
        width, height = size
        try:
            prior = self.pending.step if self.pending else None
            choice_before = (
                prior.move.before
                if prior and prior.kind == "button" and prior.move.action in CALLS
                else None
            )
            b, lay = table(result, width, height, choice_before=choice_before)
            self.last_page = None
            self.resume_count = 0
            self.resume_at = None
            step = self._selection(result, b, lay, stamp, pointer_clear)
            if step is None and self.pending and self.pending.can_confirm and age >= SELECT_MIN:
                self.cancel_offer("等待选牌动画")
                return None
            if step is None:
                step = self._retry_flat(result, b, lay, stamp, pointer_clear, timer)
            if step is None:
                step = self._next(result, b, lay, width, height)
                need(
                    self._event(step) != self.last_sent
                    or (step.kind == "hand" and self._claimed_and_redrawn(b)),
                    "已操作，等待新回合",
                )
                if step.kind == "hand":
                    step = replace(step, selection_state=self._selection_state(result, lay))
        except Wait as e:
            self.cancel_offer(
                str(e),
                invalidate_selection=bool(
                    self.pending and stamp - self.pending.started >= SELECT_MIN
                ),
            )
            return None
        except (ValueError, TypeError, IndexError, KeyError, AttributeError):
            self.cancel_offer("本帧未通过校验", invalidate_selection=True)
            return None
        self.current = step
        menu = ()
        if len(lay.marks) > 3:
            x0, y0, _ = lay.marks["过"]
            s = min(height, width * 9 / 16)
            menu = tuple(
                sorted(
                    (name, round((x0 - x) / (0.267 * s)), round((y0 - y) / (0.12 * s)))
                    for name, (x, y, _) in lay.marks.items()
                )
            )
        key = (
            step.key,
            b.hand_number,
            b.honba,
            b.hand,
            b.melds,
            b.last,
            b.riichi,
            tuple(sorted(b.actions)),
            menu,
            lay.enabled,
            tuple(c.tiles for c in lay.choices),
            size,
        )
        previous = self.previous
        self.previous = (key, step.point, stamp)
        if previous:
            old_key, point, old_stamp = previous
            if (
                key == old_key
                and CONFIRM_MIN <= stamp - old_stamp <= CONFIRM_MAX
                and all(
                    abs(a - b) <= max(3, round(height * 0.008))
                    for a, b in zip(point, step.point)
                )
            ):
                self.offered = step
                self.previous = None
                self.note = "确认已选手牌" if step.confirm else "正在核对落点"
                return step
        self.offered = None
        self.note = "复核选中状态" if step.confirm else "复核" + step.label
        return None

    def preview(self, result):
        """During a chained call show the same tile the executor will actually use."""
        candidate = self.current
        if candidate is not None and candidate.kind == "choice" and self.pending:
            for group in result.observation.layout.choices:
                if group.boxes[0] == candidate.box:
                    return replace(result, selection=group, continuation=True)
        if candidate is not None and candidate.kind == "hand" and self.pending:
            prior = self.pending.step
            if prior.label == "过" and prior.move.tile != candidate.move.tile:
                return result
            b = result.observation.board
            if b and candidate.move.before == b:
                bonus = {
                    k: result.reply[k] for k in ("doraNames", "doraCount") if k in result.reply
                }
                return replace(
                    result,
                    continuation=True,
                    reply={
                        "ok": True,
                        "action": "打",
                        "tile": candidate.move.tile,
                        "indices": [candidate.index],
                        "reason": "按上一步建议舍牌",
                        "strategy": self.pending.step.move.strategy,
                        **bonus,
                    },
                )
        return result
