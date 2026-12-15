"""Nine terminals, competing buttons, and the transition to the following hand."""

from dataclasses import replace
import unittest

from core.contracts import Discard, Issue
from core.validation import nine_terminals, normalize_reply
from execution.planner import Planner
from presentation.text import caption, view_data
from test_execution import SIZE, layout, position, read


def opening(hand="1459m1349p6s24675z", **changes):
    return replace(
        position(hand, ("流局", "过"), dora="9p", rivers=("", "", "1m", "9s")),
        **changes,
    )


def multi():
    b = position("2344456m234p457s", ("吃", "碰", "杠", "过"), Discard(3, "4m"))
    result = read(b, "吃", [5, 6], None, followTile="7s")
    return layout(
        result,
        marks={
            "杠": (1008, 762, 86),
            "过": (1275, 762, 86),
            "吃": (1275, 640, 86),
            "碰": (741, 762, 86),
        },
    )


class OpeningTest(unittest.TestCase):
    def setUp(self):
        self.plan = Planner()
        self.stamp = 0

    def offer(self, result):
        self.stamp += 0.32
        return self.plan.observe(result, SIZE, self.stamp)

    def click(self, result):
        self.assertIsNone(self.offer(result))
        action = self.offer(result)
        self.assertIsNotNone(action, self.plan.note)
        self.plan.sent(action, self.stamp + 0.09)
        return action

    def reject(self, result):
        for _ in range(3):
            self.assertIsNone(self.offer(result), result)

    def test_legality_checks_types_not_copies(self):
        self.assertTrue(nine_terminals(opening()))
        for bad in (
            opening("11119999m19p19s12z"),
            opening("19m19p19s1234567z"),
            opening(actions=("流局",)),
            opening(actions=("过",)),
            opening(actions=("流局", "吃", "过")),
            opening(dora="9p1m"),
            opening(calls=("", "555z", "", "")),
            opening(last=Discard(3, "9s")),
            opening(riichi=(True, False, False, False)),
            opening(rivers=("1z", "", "", "")),
            opening(rivers=("", "", "", "13p")),
        ):
            self.assertFalse(nine_terminals(bad))
            self.reject(read(bad, "流局", [], None))

    def test_decline_needs_flag_and_matching_tile(self):
        b = opening("19m19p19s123455z36s")
        correct = read(b, "打", [12], "3s", declinedDraw=True, route="国士无双")
        self.assertIn("跳过 · 国士无双", caption(view_data(correct)))
        for reply in (
            dict(correct.reply, declinedDraw=False),
            dict(correct.reply, declinedDraw=1),
            dict(correct.reply, route="未知"),
            dict(correct.reply, indices=[13]),
            dict(ok=True, action="过", indices=[]),
            dict(ok=True, action="流局", tile="3s", indices=[]),
        ):
            with self.assertRaises(ValueError):
                normalize_reply(b, reply)
        self.assertEqual(self.click(correct).label, "过")
        self.reject(correct)
        after = replace(b, actions=())
        self.reject(read(after, "打", [13], "6s"))
        self.assertEqual(self.click(read(after, "打", [12], "3s")).index, 12)

    def test_abort_once_even_after_timeout_and_consecutive_offers(self):
        result = read(opening(), "流局", [], None)
        self.assertIn("九种九牌", caption(view_data(result)))
        self.assertEqual(self.click(result).label, "流局")
        self.stamp += 9
        self.reject(result)
        self.reject(read(opening(actions=()), "打", [0], "1m"))
        self.assertEqual(self.plan.note, "等待下一局")
        following = read(opening("19m19p19s1234z5678m"), "流局", [], None)
        self.assertEqual(self.click(following).label, "流局")

    def test_refuse_unreliable_or_completed_abort(self):
        for b in (
            opening(warnings=(Issue("river", 2, (0,)),)),
            opening("19m19p19s1234567z3m"),
            opening("19m19p19s12345677z"),
            opening(actions=("流局", "自摸", "过")),
        ):
            self.reject(read(b, "流局", [], None))
        good = read(opening(), "流局", [], None)
        self.reject(layout(good, verified=frozenset(["过"])))
        self.reject(layout(good, uncertain_controls=True))

    def test_upper_row_alignment_and_occupied_gaps(self):
        correct = multi()
        marks = correct.observation.layout.marks
        for bad in (
            {"吃": marks["过"]},
            {"过": marks["吃"]},
            {"杠": (1120, 762, 80)},
            {"吃": (1008, 640, 86)},
            {"吃": (1275, 510, 86)},
            {"过": (1148, 719, 86)},
        ):
            self.reject(layout(correct, marks={**marks, **bad}))
        self.assertIsNone(self.offer(correct))
        changed = layout(correct, marks={**marks, "杠": marks["碰"], "碰": marks["杠"]})
        self.assertIsNone(self.offer(changed))
        self.assertIsNone(self.offer(correct))
        jitter = layout(correct, marks={**marks, "吃": (1276, 641, 84)})
        self.assertEqual(self.offer(jitter).point, (1276, 641))

    def test_win_over_all_calls(self):
        b = position("2344456m234p456s", ("吃", "碰", "杠", "荣和", "过"), Discard(3, "4m"))
        marks = {
            "吃": (1008, 640, 86),
            "碰": (1275, 640, 86),
            "杠": (741, 762, 86),
            "荣和": (1008, 762, 86),
            "过": (1275, 762, 86),
        }
        for bad in (read(b, "过", [], None), read(b, "杠", [2, 3, 4], None)):
            self.reject(layout(bad, marks=marks))
        result = layout(read(b, "荣和", [], None), marks=marks)
        self.assertEqual(self.click(result).point, (1008, 762))
