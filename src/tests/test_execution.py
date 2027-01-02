"""Exercise exact physical choices and the state machine without a desktop."""

from dataclasses import replace
import unittest

from core.contracts import Analysis, Board, Choice, Discard, Issue, Layout, Observation, unpack
from execution.guards import complete
from execution.planner import Planner, TRANSITION_LIMIT


SIZE = (1920, 1009)


def position(hand="234599m234p4s222z2s", actions=(), last=None, groups=(), **changes):
    rivers = [""] * 4
    if last:
        rivers[last.seat] = last.tile
    b = Board(
        hand,
        groups,
        (False,) * len(groups),
        round="E",
        seat="W",
        rivers=tuple(rivers),
        calls=("".join(groups), "", "", ""),
        dora="3z",
        actions=actions,
        last=last,
    )
    return replace(b, **changes)


def read(b, action="打", indices=(3,), tile="5m", **reply):
    n = len(unpack(b.hand))
    boxes = tuple((271 + 89 * i + (25 if i == 13 else 0), 866, 86, 135) for i in range(n))
    marks = {a: (1276 - 267 * (len(b.actions) - 1 - i), 762, 86) for i, a in enumerate(b.actions)}
    lay = Layout(boxes, marks, (0.94,) * n, (True,) * n, frozenset(marks))
    r = dict(ok=True, action=action, indices=list(indices), **reply)
    if tile:
        r["tile"] = tile
    return Analysis(Observation(b, lay), r)


def layout(r, **changes):
    o = r.observation
    return replace(r, observation=replace(o, layout=replace(o.layout, **changes)))


def chi():
    b = position("235567m444p2347s", ("吃", "过"), Discard(3, "4m"))
    return read(b, "吃", [0, 1], None, followTile="7s")


def menu(before, pairs):
    b = replace(before.observation.board, actions=(), last=None)
    r = read(b, "等待", [], None)
    choices = tuple(
        Choice(tuple(p), tuple((680 + 205 * i + 84 * j, 680, 80, 116) for j in range(len(p))))
        for i, p in enumerate(pairs)
    )
    o = replace(layout(r, choices=choices).observation, status="请选择鸣牌组合")
    return Analysis(o, dict(ok=False, message=o.status))


class TestExecution(unittest.TestCase):
    def setUp(self):
        self.p = Planner()
        self.t = 1.0

    def frame(self, r):
        self.t += 0.325
        return self.p.observe(r, SIZE, self.t)

    def stable(self, r):
        self.assertIsNone(self.frame(r))
        a = self.frame(r)
        self.assertIsNotNone(a, self.p.note)
        self.p.sent(a, self.t + 0.12)
        return a

    def refuse(self, r):
        for _ in range(3):
            self.assertIsNone(self.frame(r), r)

    def test_riichi_kan_only_presses_button_once_then_can_win(self):
        b = position(
            "30m222444p345s22z4p",
            ("杠", "过"),
            riichi=(True, False, False, False),
            remaining=35,
            dora="2s",
        )
        r = read(b, "暗杠", [5, 6, 7, 13], "4p", index=13)
        step = self.stable(r)
        self.assertEqual((step.kind, step.label), ("button", "杠"))
        self.refuse(r)
        after = position(
            "30m222p345s22z4m",
            ("自摸", "过"),
            groups=("4444p",),
            concealed_kan=(True,),
            riichi=b.riichi,
            remaining=34,
            dora="2s3z",
        )
        self.assertEqual(self.stable(read(after, "自摸", [10], "4m")).label, "自摸")

    def test_riichi_decline_has_no_followup_and_never_discards(self):
        b = position(
            "30m222444p345s22z4p", ("杠", "过"), riichi=(True, True, False, False), remaining=35
        )
        self.refuse(read(b, "过", [], None))
        self.refuse(read(b, "过", [], None, declinedKan=True, followTile="4p"))
        self.refuse(read(b, "打", [13], "4p", declinedKan=True))
        skip = read(b, "过", [], None, declinedKan=True)
        self.assertEqual(self.stable(skip).label, "过")
        self.refuse(skip)
        self.refuse(read(replace(b, actions=(), riichi=(False,) * 4), "打", [13], "4p"))
        self.refuse(read(replace(b, actions=()), "打", [13], "4p"))
        self.assertIsNone(self.p.pending)

    def test_riichi_kan_checks_third_party_waits_and_draw(self):
        b = position(
            "30m222444p345s22z4p", ("杠", "过"), riichi=(True, False, False, False), remaining=35
        )
        r = read(b, "暗杠", [5, 6, 7, 13], "4p")
        boxes = r.observation.layout.boxes
        x, y, w, h = boxes[-1]
        self.refuse(layout(r, boxes=boxes[:-1] + ((x - 25, y, w, h),)))
        self.refuse(read(b, "暗杠", [5, 6, 7, 12], "4p"))
        self.refuse(read(b, "暗杠", [5, 6, 7, 13], "4p", declinedKan=True))
        for changes in (
            dict(remaining=None),
            dict(remaining=0),
            dict(actions=("杠",)),
            dict(actions=("碰", "杠", "过")),
            dict(warnings=(Issue("river", 2),)),
        ):
            self.refuse(read(replace(b, **changes), "暗杠", [5, 6, 7, 13], "4p"))
        changed = replace(b, hand="11123456m789p45s1m")
        self.refuse(read(changed, "暗杠", [0, 1, 2, 13], "1m"))
        won = replace(b, hand="11123456m789p22z1m")
        self.refuse(read(won, "暗杠", [0, 1, 2, 13], "1m"))
        self.refuse(read(won, "过", [], None, declinedKan=True))
        self.assertEqual(
            self.stable(read(changed, "过", [], None, declinedKan=True)).label, "过"
        )

    def test_call_agrees_on_faces_even_when_engines_choose_other_copies(self):
        b = position("234557789m8p", ("吃", "过"), Discard(3, "6m"), ("2222z",))
        first = read(b, "吃", [4, 6], None, followTile="8p", strategy="JianYangAI")
        second = read(
            replace(b, warnings=(Issue("meld", 2),)),
            "吃",
            [3, 5],
            None,
            followTile="8p",
            strategy="日麻规则",
        )
        self.assertIsNone(self.frame(first))
        step = self.frame(second)
        self.assertIsNotNone(step, self.p.note)
        self.assertEqual(step.move.used, ("5m", "7m"))
        self.assertEqual(step.move.indices, (3, 5))
        self.assertEqual(step.move.strategy, "日麻规则")

    def test_chi_cannot_swap_red_five_or_followup_or_run(self):
        b = position("234057789m8p", ("吃", "过"), Discard(3, "6m"), ("2222z",))
        for indices, follow in (([3, 6], "8p"), ([4, 6], "9m"), ([5, 7], "8p")):
            self.p.reset()
            self.assertIsNone(self.frame(read(b, "吃", [4, 6], None, followTile="8p")))
            self.assertIsNone(self.frame(read(b, "吃", indices, None, followTile=follow)))
        b = position("234559m234p4s222z2s")
        self.assertIsNone(self.frame(read(b, "打", [3], "5m")))
        self.assertIsNone(self.frame(read(b, "打", [4], "5m")))

    def test_confirmation_never_bridges_different_hands_of_match(self):
        for change in (dict(hand_number=2), dict(honba=1)):
            self.p.reset()
            before = position(hand_number=1, honba=0)
            self.assertIsNone(self.frame(read(before)))
            after = replace(before, **change)
            self.assertIsNone(self.frame(read(after)))
            self.assertIsNotNone(self.frame(read(after)))

    def test_pending_riichi_cannot_reuse_previous_round(self):
        before = position(actions=("立直", "过"), hand_number=2, honba=0)
        self.stable(read(before, "立直"))
        self.refuse(read(replace(before, actions=(), honba=1)))

    def test_double_read_one_press_and_timeout(self):
        r = read(position())
        a = self.stable(r)
        self.assertEqual((a.kind, a.point), ("hand", (581, 924)))
        self.refuse(r)
        self.t += TRANSITION_LIMIT
        self.refuse(r)
        self.assertIsNone(self.p.pending)
        self.assertIn("已操作", self.p.note)
        self.assertEqual(self.stable(read(position(rivers=("5m", "", "", "")))).index, 3)
        self.p.reset()
        self.assertEqual(self.stable(r).index, 3)

    def test_confirm_only_the_same_newly_selected_tile_once(self):
        r = read(position())
        raised = list(r.observation.layout.boxes)
        x, y, w, h = raised[3]
        raised[3] = (x, y - 45, w, h)
        selected = layout(r, boxes=tuple(raised))
        self.stable(r)
        deadline = self.p.pending.started

        def tick(frame, clear=True):
            self.t += 0.3
            return self.p.observe(frame, SIZE, self.t, pointer_clear=clear)

        self.assertIsNone(tick(selected))
        second = tick(selected)
        self.assertTrue(second.confirm)
        self.assertEqual(second.point, (581, 879))
        self.p.sent(second, self.t + 0.12)
        self.assertEqual(self.p.pending.started, deadline)
        for _ in range(5):
            self.assertIsNone(tick(selected))
        for start, after, clear in (
            (r, r, True),
            (selected, selected, True),
            (r, selected, False),
            (r, layout(read(position(seat="N")), boxes=tuple(raised)), True),
            (r, layout(read(position(rivers=("1p", "", "", ""))), boxes=tuple(raised)), True),
            (r, layout(selected, enabled=(False,) * 14), True),
            (r, layout(selected, enabled=(False,) + (True,) * 13), True),
            (r, replace(selected, reply=dict(r.reply, tile="2m", indices=[0])), True),
        ):
            self.p.reset()
            self.stable(start)
            for _ in range(3):
                self.assertIsNone(tick(after, clear))
        self.p.reset()
        self.stable(r)
        self.t += 1.7
        self.assertIsNone(tick(selected))
        self.assertIsNone(tick(selected))

        for interrupted in (
            layout(selected, scores=()),
            layout(selected, uncertain_controls=True),
        ):
            self.p.reset()
            self.stable(r)
            self.assertIsNone(tick(interrupted))
            self.assertIsNone(tick(selected))
            self.assertIsNone(tick(selected))

        self.p.reset()
        self.stable(r)
        self.assertIsNone(tick(selected))
        self.assertTrue(tick(selected).confirm)
        self.p.cancel_offer("落点变化", invalidate_selection=True)
        self.assertIsNone(tick(selected))
        self.assertIsNone(tick(selected))

    def test_fail_closed_on_partial_or_unavailable(self):
        r = read(position())
        for bad in [
            layout(r, scores=()),
            layout(r, enabled=()),
            layout(r, uncertain_controls=True),
            layout(r, enabled=(True,) * 3 + (False,) + (True,) * 10),
            layout(r, scores=(0.69,) + (0.92,) * 13),
            layout(r, boxes=r.observation.layout.boxes[::-1]),
            read(position(seat=None)),
            read(position(round=None)),
            read(position(warnings=(Issue("count"),))),
            read(position(warnings=(Issue("hand", 0),))),
            read(position(riichi=(True, False, False, False))),
            read(position(), indices=(0,)),
            read(position(), indices=(True,)),
            read(position(), indices=(-1,)),
            read(position(), tile="0m"),
            read(position(), action="立直"),
            Analysis(r.observation, dict(ok=False, message="未确认来源")),
            Analysis(Observation(), r.reply),
        ]:
            self.p.reset()
            self.refuse(bad)

    def test_repeated_frame_timestamps_are_not_confirmation(self):
        r = read(position())
        for t in [1.0, 1.0, 1.01, 3.5, 5.2]:
            self.assertIsNone(self.p.observe(r, SIZE, t))
        self.assertIsNotNone(self.p.observe(r, SIZE, 5.55))

    def test_change_in_action_source_or_position_restarts_confirmation(self):
        a = read(position())
        b = read(position(), indices=(0,), tile="2m")
        c = layout(a, boxes=tuple((x + 12, y, w, h) for x, y, w, h in a.observation.layout.boxes))
        for r in [a, b, a, c, a]:
            self.assertIsNone(self.frame(r))
        self.assertIsNotNone(self.frame(a))

    def test_first_thirteen_tiles_cannot_discard(self):
        wait = position("234599m234p4s222z")
        self.refuse(read(wait, "等待", [], None))
        self.refuse(read(wait))
        self.stable(read(position()))
        self.refuse(read(position("23499m234p24s222z"), "等待", [], None))
        self.refuse(read(position()))  # a single old 13-tile frame cannot unlock a duplicate
        r = read(position(rivers=("5m", "", "", "")))
        self.assertEqual(self.stable(r).kind, "hand")

    def test_only_confirmed_pass(self):
        b = position("2240m6p23678s", ("碰", "过"), Discard(2, "2m"), ("444s",))
        r = read(b, "过", [], None)
        for bad in (
            layout(r, verified=frozenset({"过"})),
            read(replace(b, last=None), "过", [], None),
            read(replace(b, warnings=(Issue("river", 2, (0,)),)), "过", [], None),
            read(replace(b, actions=("荣和", "过")), "过", [], None),
            layout(r, marks={"过": (160, 750, 75), "碰": (1100, 750, 75)}),
        ):
            self.refuse(bad)
        self.assertEqual(self.stable(r).label, "过")
        self.refuse(r)
        self.refuse(read(replace(b, actions=(), last=None), "等待", [], None))
        self.refuse(r)

    def test_chi_second_menu_and_reordered_hand(self):
        r = chi()
        self.assertEqual(self.stable(r).label, "吃")
        choices = menu(r, [("3m", "5m"), ("3m", "2m"), ("5m", "6m")])
        target = self.stable(choices)
        self.assertEqual((target.kind, target.box[0]), ("choice", 885))
        self.refuse(choices)
        # New engine would discard 6m after seeing the open hand. The original
        # call promised a legal 7s and the same physical card moved to index 0.
        after = read(position("7s5567m444p234s", groups=("423m",)), indices=(3,), tile="6m")
        self.assertIsNone(self.frame(after))
        self.assertEqual(self.p.preview(after).reply["indices"], [0])
        step = self.frame(after)
        self.assertEqual((step.index, step.move.tile), (0, "7s"))

    def test_wrong_or_ambiguous_combination_is_never_guessed(self):
        for pairs in [[("2m", "3m")], [("2m", "3m"), ("3m", "2m")], [("3m", "5m"), ("5m", "6m")]]:
            self.p.reset()
            r = chi()
            self.stable(r)
            self.refuse(menu(r, pairs))
        self.refuse(read(position("5567m444p2347s", groups=("345m",)), indices=(10,), tile="7s"))
        self.refuse(read(position("5567m444p2348s", groups=("234m",)), indices=(10,), tile="8s"))

    def test_pon_selected_red_five_and_unchanged_follow(self):
        b = position("055m2378p234666s", ("碰", "过"), Discard(2, "5m"))
        r = read(b, "碰", (0, 1), None, followTile="7p")
        self.stable(r)
        m = menu(r, [("5m", "5m"), ("5m", "0m")])
        self.assertEqual(self.stable(m).box[0], 885)
        after = read(position("5m2378p234666s", groups=("505m",)), indices=(3,), tile="7p")
        self.assertEqual(self.stable(after).index, 3)

    def test_popup_preview_only_marks_the_matching_group(self):
        from presentation.text import view_data

        r = chi()
        self.stable(r)
        m = menu(r, [("3m", "5m"), ("2m", "3m")])
        self.frame(m)
        item = view_data(self.p.preview(m))
        self.assertEqual(item["boxes"], m.observation.layout.choices[1].boxes)
        self.assertEqual(item["name"], "二万、三万")
        self.assertFalse(view_data(m)["ok"])

    def test_automatic_riichi_discard_is_not_repeated(self):
        self.stable(read(position(actions=("立直", "过")), "立直"))
        b = position("23499m234p24s222z", riichi=(True, False, False, False))
        locked = Analysis(read(b).observation, {"ok": False, "message": "已立直"})
        self.refuse(locked)
        self.t += 6
        self.refuse(locked)
        self.assertIsNone(self.p.pending)

    def test_riichi_requires_real_wait_and_highlighted_tile(self):
        b = position(actions=("立直", "过"))
        self.refuse(read(b, "立直", [9], "4s"))
        self.assertEqual(self.stable(read(b, "立直")).label, "立直")
        self.refuse(read(b, "立直"))
        discard = read(position(), indices=(0,), tile="2m")
        self.refuse(layout(discard, enabled=(False,) * 14))
        active = layout(discard, enabled=tuple(i == 3 for i in range(14)))
        self.assertEqual(self.stable(active).index, 3)
        self.refuse(active)

    def test_decline_requires_skip_then_recheck(self):
        for name, key in [("杠", "declinedKan"), ("立直", "declinedReach")]:
            self.p.reset()
            b = position(actions=(name, "过"))
            self.refuse(read(b))
            self.refuse(read(replace(b, actions=(name,)), **{key: True}))
            r = read(b, **{key: True})
            self.assertEqual(self.stable(r).label, "过")
            self.refuse(r)
            self.refuse(read(position(), indices=(0,), tile="2m"))
            self.assertEqual(self.stable(read(position())).index, 3)

    def test_concealed_added_and_open_kan_wait_for_replacement(self):
        for action, r in [
            (
                "暗杠",
                read(position("1111z234678m67p99s", ("杠", "过")), "暗杠", [0, 1, 2, 3], "1z"),
            ),
            (
                "加杠",
                read(
                    position("234678m67p99s1z", ("杠", "过"), groups=("111z",)), "加杠", [10], "1z"
                ),
            ),
            (
                "杠",
                read(
                    position("111z234678m67p99s", ("杠", "过"), Discard(1, "1z")),
                    "杠",
                    [0, 1, 2],
                    None,
                ),
            ),
        ]:
            self.p.reset()
            self.assertEqual(self.stable(r).label, "杠")
            self.refuse(r)
            b = position("234678m67p99s8s", groups=("1111z",), concealed_kan=(action == "暗杠",))
            self.assertEqual(self.stable(read(b, indices=(10,), tile="8s")).index, 10)

    def test_win_only_when_shape_and_offer_match(self):
        self.refuse(read(position(actions=("自摸", "过")), "自摸", [13], "2s"))
        self.refuse(
            read(position("123456789m1112s", ("荣和", "过"), Discard(1, "4m")), "荣和", [], None)
        )
        for a, r in [
            ("自摸", read(position("123456789m11122s", ("自摸", "过")), "自摸", [13], "2s")),
            (
                "荣和",
                read(
                    position("123456789m1112s", ("荣和", "过"), Discard(1, "2s")), "荣和", [], None
                ),
            ),
        ]:
            self.p.reset()
            self.assertEqual(self.stable(r).label, a)
            self.refuse(r)
            self.t += 10
            self.refuse(r)
            self.assertIsNotNone(self.p.pending)
        for h in ["19m19p19s12345677z", "1122m3344s5566p11z", "123406m678s555z22p"]:
            self.assertTrue(complete(unpack(h)), h)
