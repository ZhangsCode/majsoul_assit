"""Select real actions with JianYangAI. The rules module owns special hands and checks."""

from collections import Counter
import random
import time

from core.contracts import WINDS, unpack
from core.validation import KuikaeError, normalize_reply

from .model import Ensemble, SearchLimit, SuitPartitions, load_strategy
from .snapshot import ForecastMemory, Position, classes, face


def delegate(b):
    """A visible reason is mandatory whenever the rules engine chooses instead."""
    buttons = set(b.actions)
    if buttons.intersection(("自摸", "荣和")) or b.riichi[0]:
        return "和牌与立直状态核对"
    if "流局" in buttons:
        return "九种九牌"
    unique = {t for t in unpack(b.hand) if t[1] == "z" or t[0] in "19"}
    if not b.melds and len(unique) >= 9:
        return "国士与特殊牌型"
    if b.warnings or not b.dora:
        return "可见牌待核"
    if b.seat not in WINDS or b.round not in WINDS or not b.hand_number:
        return "局号或风位待核"
    if b.remaining is None or b.honba is None or b.riichi_sticks is None:
        return "余牌或棒数待核"
    if (
        not b.points
        or len(b.points) != 4
        or any(n % 100 or n < 0 for n in b.points)
        or sum(b.points) + 1000 * b.riichi_sticks != 100000
    ):
        return "点数待核"
    if "立直" in buttons and b.round == "E" and b.hand_number == 4 and b.east_only is None:
        return "东四局赛制待核"
    if b.remaining == 0 or ("杠" in buttons and len(unpack(b.dora)) >= 5):
        return "海底或杠数核对"
    if "杠" in buttons and unpack(b.hand).count("1m") == 4:
        # The original policy treats the zero-based tile id 0 as false.
        return "一万暗杠复核"
    if any(b.calls[1:]) and not b.call_groups:
        return "副露分组待核"
    if b.wall_gap not in (0, 1):
        return "余牌与牌河张数不符"
    return ""


def defend(position, tile):
    target = face(tile)
    return any(target in opp.waiting_prediction for opp in position.agent.opponents)


def discard(pos):
    bot, b = pos.agent, pos.board
    buttons = set(b.actions)
    if "立直" in buttons and b.remaining >= 4 and b.points[0] >= 1000:
        reach, tile_id = bot.can_call_reach()
        if reach:
            return dict(
                ok=True,
                action="立直",
                indices=[pos.ids.index(tile_id)],
                tile=pos.tile(tile_id),
                reason="门清听牌，选择立直",
                declinedKan="杠" in buttons,
            )
    if "杠" in buttons:
        kind, tile_id = bot.should_call_kan(pos.ids[-1], False)
        if kind:
            indices = [i for i, item in enumerate(pos.ids) if item // 4 == tile_id // 4]
            return dict(
                ok=True,
                action="暗杠" if len(indices) == 4 else "加杠",
                indices=indices,
                tile=pos.tile(tile_id),
                reason="保留牌型并补摸",
            )
    tile_id = bot.to_discard_tile()
    tile = pos.tile(tile_id)
    reason = "综合牌型与进张"
    if defend(pos, tile):
        reason = "进攻选择，此牌也在对手预测待牌中"
    elif any(opp.waiting_prediction for opp in bot.opponents):
        reason = "结合对手待牌预测选牌"
    if "立直" in buttons:
        reason = "保留默听"
    return dict(
        ok=True,
        action="打",
        indices=[pos.ids.index(tile_id)],
        tile=tile,
        reason=reason,
        declinedReach="立直" in buttons,
        declinedKan="杠" in buttons,
    )


def respond(pos, meld_type):
    b, bot = pos.board, pos.agent
    incoming = pos.incoming
    if incoming is None:
        raise ValueError("来牌待核")
    if "杠" in b.actions and b.remaining > 1:
        kind, _ = bot.should_call_kan(incoming, True)
        if kind == meld_type.KAN:
            return dict(
                ok=True,
                action="杠",
                indices=[i for i, t in enumerate(pos.ids) if t // 4 == incoming // 4],
                reason="选择大明杠，等待补摸",
            )
    meld, _ = bot.try_to_call_meld(incoming, "吃" in b.actions and b.last.seat == 3)
    if not meld:
        reason = "保留门清" if not bot.is_open_hand else "保留当前牌型"
        if any("Almost riichi" in m for m in pos.messages):
            reason = "接近听牌，保留立直机会"
        return dict(ok=True, action="过", indices=[], reason=reason)
    action = {meld_type.CHI: "吃", meld_type.PON: "碰"}[meld.type]
    chosen = [t for t in meld.tiles if t != incoming]
    indices = sorted(pos.ids.index(t) for t in chosen)
    bot.call_meld(meld)
    if Counter(bot.tiles136) != Counter(t for t in pos.ids if t not in chosen):
        raise ValueError("鸣牌后手牌不一致")
    follow = pos.tile(bot.to_discard_tile())
    return dict(
        ok=True, action=action, indices=indices, followTile=follow, reason="鸣牌后调整牌型"
    )


class Strategy:
    def __init__(self):
        jy, self.table = load_strategy()
        # This module is private to the verified local worker. Keep the
        # upstream files byte-identical and use its original enumeration.
        self.partitions = SuitPartitions(jy.HandParti.partition)
        jy.HandParti.partition = staticmethod(self.partitions)
        self.player, self.opponent = classes(jy)
        self.meld = jy.Meld
        self.model = Ensemble()
        self.memory = ForecastMemory()

    def propose(self, board):
        why = delegate(board)
        if why:
            return {"delegate": why}
        # Leave room for local rule checks and the second visual confirmation.
        self.partitions.deadline = time.perf_counter() + 0.40
        try:
            # The upstream policy samples certain defensive ties. Keep the
            # same choice across duplicate frames and through a skip button.
            random.seed("|".join([board.hand, *board.rivers, *board.calls, board.dora]))
            pos = Position(board, self)
            if board.size == 14:
                advice = discard(pos)
            elif board.actions:
                advice = respond(pos, self.meld)
            else:
                return {"waiting": True, "predictions": pos.forecasts}
            normalize_reply(board, advice)  # includes kuikae, button and exact red tile checks
            return {"choice": advice, "predictions": pos.forecasts}
        except SearchLimit:
            return {"delegate": "JianYangAI 拆牌耗时较长，改用本帧规则建议"}
        except KuikaeError as exc:
            return {"delegate": str(exc)}
        except (KeyError, IndexError, TypeError, ValueError, ArithmeticError, AssertionError):
            return {"delegate": "模型动作或牌局待核"}
        finally:
            self.partitions.deadline = None
