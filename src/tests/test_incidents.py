"""Replay stalls with a fake clock. No live windows or system input."""

import base64
import json
import unittest
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import cv2
import numpy as np
from PyQt5.QtWidgets import QApplication

from core.contracts import (
    Analysis,
    Board,
    Discard,
    Issue,
    Observation,
    Settlement,
    RoundEvent,
    RoundLog,
)
from core.pipeline import Pipeline
from desktop.autoplay import Autoplay
from desktop.debug import Recorder
from desktop.incidents import chi_followup, lone_countdown
from desktop.session import Session
from execution.planner import Planner
from recognition.settlement import OFFLINE, RESUME
from test_execution import SIZE, menu, read
from test_session import StubController, StubPipeline, StubView
from tools.debug_report import load, response_windows, show_incidents


def data(path):
    return json.loads(
        path.read_text("utf8")
        .split('id="data" type="application/json">')[1]
        .split("</script>")[0]
    )


def scene(river="", draw=False, **changes):
    b = Board(
        "123456789m1112s" + ("7p" if draw else ""),
        seat="E",
        round="E",
        hand_number=1,
        honba=0,
        remaining=40,
        rivers=(river, "", "", ""),
    )
    return Analysis(
        Observation(replace(b, **changes)), dict(ok=True, action="打" if draw else "等待")
    )


class TestIncidents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.home = Path(root.name)
        self.rec = Recorder(self.home)
        self.addCleanup(self.rec.close)
        self.rec.enable(True)
        self.w = self.rec.stalls
        self.pic = np.full((360, 640, 3), 190, np.uint8)

    def feed(self, a, start, count):
        for i in range(count):
            t = start + i * 0.5
            self.w.frame(t, self.pic, "jianyang")
            self.w.observe(t + 0.12, t, a, None)
            self.rec.queue.join()

    def rows(self, kind="incident"):
        self.rec.queue.join()
        return [r for r in load(self.home)[1] if r["kind"] == kind]

    def clip(self, n=0):
        row = self.rows()[n]
        return data(self.home / "incidents" / row["clip"])

    def test_pon_after_chi_disappears_keeps_missed_clip_and_adds_evidence(self):
        tile = Discard(3, "7s")
        old = RoundEvent(37, "discard", 3, "7s")
        call = RoundEvent(38, "call", 1, "777s", source=3, taken="7s")
        b = scene(
            hand="11223m2457p4456s",
            last=tile,
            actions=("吃", "过"),
            rivers=("", "", "", "7s"),
            history=RoundLog((old,), True),
            call_groups=((), (), (), ()),
        ).observation.board
        offered = read(b, "过", [], None)
        idle = replace(b, actions=(), last=None)
        after = replace(
            idle,
            rivers=("",) * 4,
            calls=("", "777s", "", ""),
            call_groups=((), ("777s",), (), ()),
            history=RoundLog((old, call), True),
        )
        for t in (0, 0.5, 1):
            self.w.frame(t, self.pic, "jianyang")
            self.w.observe(t + 0.12, t, offered, 10 if t == 0 else None)
        self.feed(read(idle, "等待", [], None), 1.5, 1)
        self.feed(read(after, "等待", [], None), 2.0, 1)
        self.assertFalse(self.rows("priority"))
        self.w.frame(4.65, self.pic, "jianyang")
        self.assertIsNotNone(self.w.active)
        self.w.observe(4.76, 4.65, read(after, "等待", [], None), None)
        (alert,) = self.rows()
        self.assertEqual(alert["type"], "missed")
        (event,) = self.rows("priority")
        self.assertEqual(event["incident"], alert["id"])
        self.assertEqual(event["frame"], 10)
        self.assertEqual(event["reason"], "随后下家碰了上家的七索")
        self.assertEqual(self.clip()["info"]["followup"], event["reason"])
        self.assertFalse(self.rows("click"))
        with patch("builtins.print") as output:
            show_incidents(load(self.home)[1], self.home)
            self.assertIn(event["reason"], str(output.call_args_list))
        rows = [
            dict(kind="frame", id=10, automatic=True, engine="jianyang", verified=["吃", "过"]),
            dict(kind="frame", id=11, automatic=True, engine="jianyang", state={"actions": []}),
            event,
        ]
        self.assertEqual(list(response_windows(rows, "jianyang"))[0][0], "priority")
        rows.append(dict(kind="click", frame=10))
        self.assertEqual(list(response_windows(rows, "jianyang"))[0][0], "submitted")
        for bad in (
            replace(after, honba=1),
            replace(after, warnings=(Issue("meld", 1),)),
            replace(after, call_groups=b.call_groups),
            replace(after, rivers=b.rivers),
            replace(after, history=RoundLog((old, call), False)),
        ):
            self.assertFalse(chi_followup(b, bad))
        for change in (
            dict(seat=0),
            dict(step=39),
            dict(taken="6s"),
            dict(source=2),
            dict(tiles="567s"),
        ):
            bad_call = replace(call, **change)
            self.assertFalse(
                chi_followup(
                    b,
                    replace(
                        after,
                        history=RoundLog((old, bad_call), True),
                        call_groups=((), (bad_call.tiles,), (), ()),
                    ),
                )
            )
        kan = replace(call, seat=2, tiles="7777s")
        other = replace(
            after,
            history=RoundLog((old, kan), True),
            call_groups=((), (), ("7777s",), ()),
            calls=("", "", "7777s", ""),
        )
        self.assertEqual(chi_followup(b, other), "随后对家杠了上家的七索")

    def test_ambiguous_menu_cannot_shorten_river_and_create_a_false_discard(self):
        full = scene("4z1p6z4p8s7m1z")
        hidden = scene("4z1p6z4p8s7m")
        hidden = replace(
            hidden,
            observation=replace(
                hidden.observation,
                layout=replace(hidden.observation.layout, uncertain_controls=True),
            ),
        )
        self.feed(full, 0, 3)
        self.feed(hidden, 1.5, 6)
        self.feed(full, 4.5, 3)
        self.assertFalse(self.rows())
        self.feed(scene("4z1p6z4p8s7m1z3p"), 6, 3)
        self.assertEqual([row["type"] for row in self.rows()], ["discard"])

    def test_pon_during_temporary_table_loss_still_explains_a_turn_alert(self):
        old = RoundEvent(15, "discard", 3, "9p")
        call = RoundEvent(16, "call", 2, "999p", source=3, taken="9p")
        before = scene(
            hand="456m78p13s",
            melds=("123m", "333z"),
            last=Discard(3, "9p"),
            actions=("吃", "过"),
            rivers=("", "", "", "9p"),
            history=RoundLog((old,), True),
            call_groups=(("123m", "333z"), (), (), ()),
        ).observation.board
        offered = read(before, "过", [], None)
        self.feed(offered, 0, 4)
        self.w.frame(2.66, self.pic, "jianyang")
        self.w.frame(2.98, self.pic, "jianyang")
        self.assertIsNone(self.w.turn)
        after = replace(
            before,
            actions=(),
            last=None,
            rivers=("",) * 4,
            history=RoundLog((old, call), True),
            call_groups=(("123m", "333z"), (), ("999p",), ()),
        )
        self.feed(read(after, "等待", [], None), 3.1, 10)
        self.assertEqual([row["type"] for row in self.rows()], ["turn"])
        self.assertEqual(self.clip()["info"]["followup"], "随后对家碰了上家的九筒")

    def test_exact_rejected_image_is_extra_not_a_press_or_a_new_timeout(self):
        self.feed(scene(draw=True), 0, 4)
        sample = np.full_like(self.pic, 105)
        self.w.rejected(1.625, sample, "舍牌 · 按下前 · 第 4 张手牌有变化 · 413 ms")
        self.assertEqual(self.w.last_frame, 1.5)
        self.assertIsNone(self.w.recent_press)
        self.assertIsNone(self.w.active)
        self.assertFalse(self.rows())
        self.feed(scene(draw=True), 2, 3)
        self.assertEqual(self.rows()[0]["type"], "turn")
        self.assertEqual(self.rows()[0]["duration"], 2.5)
        self.w.reset("结束")
        clip = self.clip()
        ((t, reason),) = [(ms, e["rejected"]) for ms, e in clip["events"] if "rejected" in e]
        self.assertEqual(t, -995)  # First identified draw at 0.12, trigger at 2.62.
        self.assertEqual(self.rows("rejected")[0]["reason"], reason)
        self.assertFalse(any("press" in e for _, e in clip["events"]))
        ((ms, _, encoded),) = [f for f in clip["frames"] if f[1] == "复核"]
        self.assertEqual(t, ms)
        frame = cv2.imdecode(np.frombuffer(base64.b64decode(encoded), np.uint8), 1)
        self.assertLess(frame[112, 25].max(), 10)
        self.assertAlmostEqual(int(frame[190, 300, 0]), 105, delta=2)
        self.assertTrue((sample == 105).all())

    def test_transient_rejection_only_archives_the_changed_slot_in_order(self):
        self.feed(scene(draw=True), 0, 4)
        sample = np.full_like(self.pic, 105)
        self.w.rejected(1.61, sample, "牌变了", (self.pic, (308, 307, 31, 48)))
        self.w.rejected(1.62, sample, "非手牌", (self.pic, (308, 115, 31, 48)))
        self.w.rejected(1.63, sample, "尺寸变了", (self.pic[:150], (308, 307, 31, 48)))
        self.w.rejected(1.64, None, "采集失败", (self.pic, (308, 307, 31, 48)))
        rows = self.rows("rejected")
        self.assertEqual(["comparison" in r for r in rows], [True, False, False, False])
        path = self.home / rows[0]["comparison"]
        pair = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        self.assertEqual(pair.shape, (48, 62, 3))
        self.assertTrue((pair[:, :31] == 190).all())
        self.assertTrue((pair[:, 31:] == 105).all())
        self.assertEqual(list(self.home.glob("*.png")), [path])
        self.assertIsNone(self.w.active)
        self.assertFalse(self.rows())
        with patch("builtins.print") as output:
            show_incidents(rows, self.home)
            self.assertIn(path.name, str(output.call_args_list))
            path.unlink()
            show_incidents(rows, self.home)
            self.assertIn("图片已轮换", str(output.call_args_list))

    def test_rejection_cannot_capture_outside_active_visible_game(self):
        rect = (3, 2, 30, 640, 360)
        front = rect
        player = StubController()
        session = Session(
            StubPipeline(),
            StubView(),
            player=player,
            debug=self.rec,
            locate=lambda: front,
            clock=lambda: 1.6,
            grab=lambda rect: self.fail("unexpected grab"),
        )
        try:
            session.review()
            self.feed(scene(), 0, 3)
            detail = (self.pic, (308, 307, 31, 48))
            session._rejected(rect, self.pic, "仅提示", detail)
            session.set_automatic(True)
            session._rejected(rect, self.pic, "可见")
            session._rejected(rect, self.pic[:240], "尺寸变化", detail)
            session._rejected(rect, None, "无画面")
            session._rejected(rect, np.zeros_like(self.pic), "空白")
            session.covered = True
            session._rejected(rect, self.pic, "遮挡", detail)
            session.covered = False
            session.offline = True
            session._rejected(rect, self.pic, "下线")
            session.offline = False
            front = None
            session._rejected(rect, self.pic, "失焦", detail)
            front = rect
            self.w.unavailable(1.55, "窗口切换")
            session._rejected(rect, self.pic, "采样间断")
            self.assertEqual(
                [r["reason"] for r in self.rows("rejected")],
                ["可见", "尺寸变化", "无画面", "空白"],
            )
            self.assertEqual(sum(f[2] == "复核" for f in self.w.clips.frames), 1)
            self.assertFalse(list(self.home.glob("*.png")))
            self.assertEqual(self.rec.errors, 0)
        finally:
            session.debug = None
            session.close()

    def test_thinning_retains_recent_rejection_and_bounded_size(self):
        store = self.w.clips
        store.mask = lambda im: im
        for i in range(145):
            store.push(i, self.pic[:80, :80], 0, "复核" if i in (25, 75, 119, 143) else None)
        self.assertEqual(len(store.frames), 73)
        self.assertEqual(
            [t for t, _, marker in store.frames if marker == "复核"], [25, 75, 119, 143]
        )
        self.assertEqual(sum(len(buf) for _, buf, _ in store.frames), store.size)

    def test_unknown_static_reward_then_recovery_and_early_snapshot(self):
        self.feed(scene(), 0, 10)
        unknown = Analysis(Observation(status="等待清晰牌桌"), dict(ok=False))
        self.feed(unknown, 5, 31)
        self.assertEqual([row["type"] for row in self.rows()], ["page"])
        first = self.clip()
        self.assertFalse(first["end"])
        self.assertLess(abs(first["frames"][-1][0]), 501)
        # The wait is longer than the normal 10 s buffer. Preserve its onset.
        self.assertLess(first["frames"][0][0], -16000)
        self.assertEqual(first["events"][0][1]["status"], "牌桌")
        self.w.press(20.45, "获得奖励", "")
        self.feed(scene(), 20.5, 10)
        clip = self.clip()
        self.assertTrue(clip["end"])
        self.assertGreater(clip["frames"][-1][0], 3000)
        self.assertEqual(len(self.rows()), 1)
        self.assertTrue(any(e.get("press") == "获得奖励" for t, e in clip["events"]))
        image = cv2.imdecode(np.frombuffer(base64.b64decode(clip["frames"][0][2]), np.uint8), 1)
        self.assertLess(image[112, 25].max(), 10)
        self.assertGreater(image[190, 300].min(), 180)
        self.assertTrue((self.pic == 190).all())

    def test_flickering_reward_and_brief_table_read_preserve_the_entry_click(self):
        unknown = Analysis(Observation(status="等待清晰牌桌"), {})
        reward = Analysis(
            Observation(status="获得奖励", settlement=Settlement("获得奖励", (10, 20))), {}
        )
        self.feed(scene(), 0, 8)
        self.w.press(3.9, "结算确认", "")
        for i in range(100):
            # Every few seconds the reader briefly sees the old table behind the overlay.
            observation = scene() if i % 10 == 9 else (unknown, reward)[i % 2]
            self.feed(observation, 4 + i * 0.5, 1)
        self.assertEqual(len(self.rows()), 1)
        row = self.rows()[0]
        self.assertIn("获得奖励", row["reason"])
        self.assertTrue(14 <= row["duration"] < 15)
        clip = self.clip()
        self.assertTrue(any(e.get("press") == "结算确认" for _, e in clip["events"]))
        self.assertIn("时限", clip["end"])
        self.feed(scene(), 54, 4)
        self.feed(reward, 56, 12)
        self.assertEqual(len(self.rows()), 2)

    def test_changing_unrecognized_animation_has_an_absolute_timeout(self):
        unknown = Analysis(Observation(status="等待清晰牌桌"), {})
        self.feed(scene(), 0, 8)
        for i in range(74):
            self.pic = np.full_like(self.pic, 95 if (i // 8) % 2 else 205)
            self.feed(unknown, 4 + i * 0.5, 1)
        self.assertEqual([r["type"] for r in self.rows()], ["unknown"])
        self.assertLess(self.clip()["frames"][0][0], -36000)
        self.feed(scene(), 41, 9)
        self.assertTrue(self.clip()["end"])

    def test_obscured_reward_is_not_labeled_as_the_previous_click(self):
        ranking = Analysis(
            Observation(status="结算确认", settlement=Settlement("结算确认", (10, 20))), {}
        )
        self.feed(ranking, 0, 6)
        self.w.press(2.85, "结算确认", "")
        self.feed(Analysis(Observation(status="等待清晰牌桌"), {}), 3, 31)
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("未识别页面", self.rows()[0]["reason"])
        self.assertGreaterEqual(self.rows()[0]["stamp"], 17)
        self.assertTrue(any(e.get("press") == "结算确认" for _, e in self.clip()["events"]))

    def test_winning_hand_still_visible_after_the_button_disappears(self):
        self.feed(scene(draw=True, actions=("自摸", "过")), 0, 3)
        self.w.press(1.4, "自摸", "")
        self.feed(scene(draw=True), 1.5, 4)
        self.feed(Analysis(Observation(status="等待清晰牌桌"), {}), 3.5, 12)
        self.assertFalse(self.rows())
        self.feed(scene(draw=True, hand_number=2), 9.5, 8)
        self.assertEqual([r["type"] for r in self.rows()], ["turn"])
        self.assertGreaterEqual(self.rows()[0]["stamp"], 12)

    def test_round_end_still_watches_the_prompt_and_real_countdown(self):
        win = scene(draw=True, actions=("自摸", "过"))
        self.feed(win, 0, 3)
        self.w.press(1.4, "自摸", "")
        self.feed(win, 1.5, 8)
        self.assertEqual([r["type"] for r in self.rows()], ["turn"])
        self.w.reset("下一局")
        self.feed(win, 6, 3)
        self.w.press(7.4, "自摸", "")
        with patch("desktop.incidents.countdown", return_value=True):
            self.feed(scene(draw=True), 7.5, 8)
        self.assertEqual([r["type"] for r in self.rows()], ["turn", "turn"])

    def test_transient_dialog_does_not_erase_a_recorded_click(self):
        ranking = Analysis(Observation(settlement=Settlement("结算确认", (10, 20))), {})
        self.feed(ranking, 0, 2)
        self.w.press(0.9, "结算确认", "")
        self.feed(Analysis(Observation(modal=True), {}), 1, 2)
        self.feed(ranking, 2, 12)
        self.assertIn("已点结算确认", self.rows()[0]["reason"])
        self.assertTrue(any(e.get("press") == "结算确认" for _, e in self.clip()["events"]))

    def test_reward_reports_whether_a_click_was_sent(self):
        page = Analysis(
            Observation(status="获得奖励", settlement=Settlement("获得奖励", (10, 20))), {}
        )
        self.feed(page, 0, 14)
        self.assertIn("未记录到点击", self.rows()[0]["reason"])
        self.w.reset("下一局")
        self.feed(page, 7, 4)
        self.w.press(8.9, "获得奖励", "")
        self.feed(page, 9, 12)
        rows = self.rows()
        self.assertEqual(len(rows), 2)
        self.assertIn("已点获得奖励", rows[1]["reason"])
        self.assertGreaterEqual(rows[1]["stamp"], 13.9)
        self.assertTrue(any(e.get("press") == "获得奖励" for _, e in self.clip(1)["events"]))

    def test_long_scoring_animation_then_rematch_does_not_share_one_deadline(self):
        unknown = Analysis(Observation(status="等待清晰牌桌"), {})
        self.feed(scene(), 0, 6)
        for i in range(4):
            self.pic = np.full_like(self.pic, 95 if i % 2 else 180)
            self.feed(unknown, 3 + 6 * i, 12)
        for i, label in enumerate(("结算确认", "结算确认", "再来一场", "确认再来一场")):
            page = Analysis(
                Observation(status=label, settlement=Settlement(label, (10, 20))), {}
            )
            self.feed(page, 27 + 2 * i, 2)
            self.w.press(27.9 + 2 * i, label, "")
            self.feed(unknown, 28 + 2 * i, 2)
        self.feed(unknown, 35, 16)
        self.pic = np.full_like(self.pic, 200)
        self.feed(unknown, 43, 35)
        self.feed(scene(), 60.5, 8)
        self.assertEqual(self.rows(), [])

    def test_confirmed_rematch_still_saves_an_unusually_long_load(self):
        action = "确认再来一场"
        dialog = Analysis(
            Observation(status=action, settlement=Settlement(action, (10, 20))), {}
        )
        self.feed(dialog, 0, 2)
        self.w.press(0.9, action, "")
        self.feed(Analysis(Observation(status="等待清晰牌桌"), {}), 1, 74)
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("续局", self.rows()[0]["reason"])
        self.assertGreaterEqual(self.rows()[0]["duration"], 35)
        self.assertTrue(any(e.get("press") == action for _, e in self.clip()["events"]))

    def test_visible_rematch_dialog_is_not_a_loading_screen(self):
        action = "确认再来一场"
        dialog = Analysis(
            Observation(status=action, settlement=Settlement(action, (10, 20))), {}
        )
        self.feed(dialog, 0, 2)
        self.w.press(0.9, action, "")
        self.feed(dialog, 1, 28)
        self.assertFalse(self.rows())
        self.feed(dialog, 15, 4)
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("确认框", self.rows()[0]["reason"])
        self.assertEqual(self.rows()[0]["duration"], 15)

    def test_new_reward_ends_loading_grace_even_if_title_then_flickers(self):
        action = "确认再来一场"
        dialog = Analysis(
            Observation(status=action, settlement=Settlement(action, (10, 20))), {}
        )
        reward = Analysis(
            Observation(status="获得奖励", settlement=Settlement("获得奖励", (10, 20))), {}
        )
        self.feed(dialog, 0, 2)
        self.w.press(0.9, action, "")
        self.feed(reward, 1, 3)
        self.feed(Analysis(Observation(status="等待清晰牌桌"), {}), 2.5, 30)
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("未识别页面", self.rows()[0]["reason"])
        self.assertTrue(14 <= self.rows()[0]["duration"] < 15)

    def test_modal_and_settlement_even_without_table_and_no_repeat_on_long_freeze(self):
        reward = Analysis(
            Observation(status="获得奖励", settlement=Settlement("获得奖励", (10, 20))), {}
        )
        self.feed(reward, 0, 81)
        self.assertEqual(len(self.rows()), 1)
        self.assertIn("获得奖励", self.rows()[0]["reason"])
        self.assertIn("时限", self.clip()["end"])
        self.feed(Analysis(Observation(modal=True), {}), 41, 13)
        self.assertEqual(len(self.rows()), 2)
        self.assertIn("弹窗", self.rows()[1]["reason"])
        self.rec.clicked("获得奖励", reward)
        self.assertEqual(len(self.rows("page")), 1)
        self.assertEqual(len(self.rows("click")), 0)

    def test_unsubmitted_turn_survives_flicker_and_records_rightmost(self):
        self.feed(scene(), 0, 5)
        self.feed(scene(draw=True), 2.5, 4)
        self.feed(Analysis(Observation(status="手牌待确认"), {}), 4.5, 1)
        self.feed(scene(draw=True), 5, 7)
        self.feed(scene("7p"), 8.5, 10)
        self.assertEqual([r["type"] for r in self.rows()], ["turn"])
        self.assertTrue(any("最右" in e.get("alert", "") for _, e in self.clip()["events"]))

    def test_confirmed_discard_without_prior_prompt_and_animation_misread(self):
        self.feed(scene(), 0, 5)
        self.feed(scene("8m"), 2.5, 1)
        self.feed(scene(), 3, 4)
        self.assertEqual(self.rows(), [])
        self.feed(scene("6z"), 5, 2)
        self.assertEqual([r["type"] for r in self.rows()], ["discard"])

    def test_discard_after_occlusion_preserves_the_rightmost_draw_and_click(self):
        self.feed(scene("123z", draw=True), 0, 3)
        self.w.press(1.4, "舍牌", "3m")
        self.feed(scene("12z"), 1.5, 1)
        self.feed(scene("123z7p", warnings=(Issue("river", 1, (4,)),)), 2, 2)
        row = self.rows()[0]
        self.assertIn("提交 3m", row["reason"])
        self.assertIn("最右牌", row["reason"])
        self.assertEqual(self.clip()["events"][-3][1]["warnings"][0]["seat"], 1)

    def test_correct_discard_after_single_bad_river_frame_is_not_a_timeout(self):
        self.feed(scene("123z", draw=True), 0, 3)
        self.w.press(1.4, "舍牌", "7p")
        self.feed(scene("13z"), 1.5, 1)
        self.feed(scene("123z7p"), 2, 5)
        self.assertFalse(self.rows())

    def test_normal_opponents_riichi_and_matching_click_are_not_stalls(self):
        self.feed(scene(), 0, 35)
        self.feed(scene(draw=True), 17.5, 2)
        self.w.press(18.3, "舍牌", "7p")
        self.feed(scene("7p"), 18.5, 4)
        self.feed(scene("7p", True, riichi=(True, False, False, False)), 20.5, 11)
        self.feed(scene("77p", riichi=(True, False, False, False)), 26, 4)
        self.assertEqual(self.rows(), [])
        self.assertFalse((self.home / "incidents").exists())

    def test_timer_only_during_unread_and_click_after_trigger(self):
        unknown = Analysis(Observation(), {})
        with patch("desktop.incidents.turn_timer", return_value=123):
            self.feed(unknown, 0, 8)
        self.w.press(3.92, "确认选牌", "1p")
        self.feed(scene(), 4, 10)
        self.assertEqual(self.rows()[0]["type"], "turn")
        self.assertTrue(self.clip()["frames"][0][1])
        self.assertTrue(any(e.get("press") == "确认选牌" for _, e in self.clip()["events"]))

    def test_a_pass_and_a_timely_discard_do_not_trigger_on_the_next_capture(self):
        self.feed(scene(draw=True, actions=("立直", "过")), 0, 3)
        self.w.press(1.35, "过", "")
        self.feed(scene(draw=True), 1.5, 2)
        self.w.press(2.35, "舍牌", "7p")
        self.feed(scene("7p"), 2.8, 10)
        self.assertFalse(self.rows())

    def test_mismatch_requires_a_stable_river_and_matches_current_advice(self):
        self.feed(scene(draw=True), 0, 2)
        self.w.press(0.78, "舍牌", "7p")
        self.feed(scene("2p"), 1, 1)
        self.feed(scene("7p"), 1.5, 4)
        self.assertFalse(self.rows())
        self.feed(scene("7p", True), 3.5, 2)
        self.w.press(4.3, "舍牌", "2m")
        self.feed(scene("77p"), 4.5, 8)
        self.assertIn("提交 2m", self.rows()[0]["reason"])

    def test_pipeline_separates_read_and_decision_times_including_timeout(self):
        from unittest.mock import Mock

        reader, engine = Mock(), Mock()
        reader.read.return_value = scene(draw=True).observation
        engine.decide.side_effect = TimeoutError()
        pipe = Pipeline(reader, engine)
        with patch("core.pipeline.validate_observation"), patch(
            "core.pipeline.perf_counter", side_effect=(2.0, 2.235, 3.242)
        ):
            result = pipe.process(self.pic, 1.0)
        self.assertEqual(result.timings, (235, 1007))
        self.assertIn("决策超时", result.reply["message"])
        self.assertNotIn("timings", result.observation.board.to_wire())
        self.assertEqual(result, replace(result, timings=None))
        reader.read.return_value = Observation(status="等待清晰牌桌")
        with patch("core.pipeline.perf_counter", side_effect=(4.0, 4.041)):
            result = pipe.process(self.pic, 3.0)
        self.assertEqual(result.timings, (41, None))
        engine.decide.assert_called_once()

    def test_expired_analysis_records_cost_without_suggesting_or_clicking(self):
        rect = (1, 0, 0, 640, 360)
        view, player = StubView(), StubController()
        player.hold = lambda *args, **kw: None
        session = Session(
            StubPipeline(),
            view,
            player=player,
            debug=self.rec,
            locate=lambda: rect,
            clock=lambda: 5.0,
        )
        try:
            session.review()
            session.set_automatic(True)
            self.feed(scene(), 0, 4)
            future = Future()
            result = replace(
                scene(draw=True),
                timings=(312, 1014),
                reply={"ok": False, "message": "决策超时，下一帧重试"},
            )
            future.set_result(result)
            session.finish((session.epoch, 3.4, rect, future, self.pic))
            self.assertFalse(player.events or view.items)
            self.assertEqual(self.w.last_result, 1.62)
            self.assertIsNone(self.w.turn)
            self.w.frame(5.1, self.pic, "jianyang")
            (late,) = [e for _, e in self.clip()["events"] if "决策超时" in e.get("status", "")]
            self.assertEqual(late["timings"], [312, 1014])
            self.assertNotIn("hand", late)
            self.assertNotIn("action", late)
        finally:
            session.debug = None
            session.close()

    def test_no_time_bank_counts_as_an_operation_signal_only_for_recording(self):
        from recognition.choices import countdown

        assets = Path(__file__).resolve().parents[2] / "validation"
        strip = cv2.imdecode(
            np.frombuffer((assets / "details/countdown-solo.png").read_bytes(), np.uint8), 1
        )
        table = np.zeros((1009, 1920, 3), np.uint8)
        for digit in np.hsplit(strip, 5):
            table[693:840, 1432:1610] = digit
            self.assertFalse(countdown(table))
            for w in (
                640,
                800,
                960,
                1024,
                1152,
                1280,
                1366,
                1440,
                1536,
                1600,
                1680,
                1920,
                2048,
                2560,
                3840,
            ):
                self.pic = cv2.resize(
                    table, (w, round(1009 * w / 1920)), interpolation=cv2.INTER_AREA
                )
                self.assertTrue(lone_countdown(self.pic), w)
        self.pic = cv2.resize(table, (960, 505))
        self.feed(Analysis(Observation(status="手牌待确认"), {}), 0, 9)
        self.assertEqual([r["type"] for r in self.rows()], ["turn"])
        self.assertFalse(self.rows("click"))
        self.assertEqual(self.clip()["frames"][0][1], "倒计时")
        table[718:811, 1466:1526] = 213
        self.assertFalse(lone_countdown(table))
        for path in (assets / "settlement").glob("*.png"):
            frame = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)[23:]
            self.assertFalse(lone_countdown(frame), path.name)

    def test_analysis_backlog_with_live_capture_and_safe_timeline(self):
        self.feed(scene(), 0, 3)
        self.w.control(1.2, "</script><script>evil()")
        for i in range(9):
            self.w.frame(1.5 + i * 0.5, self.pic, "mortal")
            self.rec.queue.join()
        self.assertEqual(self.rows()[0]["type"], "analysis")
        self.w.reset("失焦")
        self.assertEqual(self.clip()["end"], "失焦")
        self.assertNotIn(
            "<script>evil", (self.home / "incidents" / self.rows()[0]["clip"]).read_text("utf8")
        )
        self.assertEqual(self.rec.errors, 0)

    def test_focus_gap_metadata_only_and_no_cross_window_pixels(self):
        self.feed(scene(draw=True), 0, 4)
        self.w.unavailable(2, "雀魂离开前台")
        self.w.unavailable(5, "雀魂离开前台")
        self.feed(scene(draw=True), 11, 3)
        self.assertEqual(self.rows("gap")[0]["duration"], 9)
        self.assertNotIn("clip", self.rows("gap")[0])
        self.assertEqual(self.rows(), [])
        self.feed(scene(draw=True), 12.5, 6)
        self.assertGreaterEqual(self.clip()["frames"][0][0], -3100)
        self.rec.enable(False)
        self.rec.queue.join()
        self.assertEqual(len(self.w.clips.frames), 0)
        self.assertTrue(self.clip()["end"])

    def test_caption_press_saves_before_and_only_new_frames_after_recovery(self):
        self.feed(scene(), 0, 8)
        self.w.unavailable(4, "雀魂离开前台")
        self.w.focus_attempt(7, "前台窗口不可见，等待切回")
        self.assertFalse(self.rows())
        self.w.focus_attempt(10, "前台窗口不可见，已点雀魂标题栏", True)
        self.assertEqual(self.rows()[0]["type"], "focus")
        before = self.clip()
        self.assertNotIn("超过 10 秒", before["info"]["reason"])
        self.assertLess(before["frames"][-1][0], -6000)
        self.pic[:] = 95
        self.feed(scene(), 10.5, 2)
        self.w.press(11.45, "过", "")
        self.feed(scene(), 11.5, 14)
        self.assertEqual([r["type"] for r in self.rows()], ["focus", "resumed"])
        self.assertEqual(self.rows("gap")[0]["duration"], 6.5)
        after = self.clip(1)
        self.assertIn("已记录点击", after["info"]["reason"])
        self.assertTrue(any(e.get("press") == "过" for _, e in after["events"]))
        self.assertGreaterEqual(len(after["frames"]), 8)
        for _, _, raw in after["frames"]:
            frame = cv2.imdecode(np.frombuffer(base64.b64decode(raw), np.uint8), 1)
            self.assertAlmostEqual(int(frame[190, 300, 0]), 95, delta=2)

    def test_focus_tail_defers_to_offline_or_unknown_screen(self):
        for a in (
            Analysis(Observation(), {}),
            Analysis(Observation(settlement=Settlement(OFFLINE, (1, 2))), {}),
        ):
            self.w.reset("切换牌桌")
            self.feed(scene(), 0, 8)
            self.w.unavailable(4, "雀魂离开前台")
            self.feed(a, 17, 16)
        self.assertEqual([r["type"] for r in self.rows()], ["focus", "focus", "offline"])

    def test_recovery_attempt_remains_in_gap_if_later_focus_requests_fail(self):
        self.feed(scene(), 0, 3)
        self.w.unavailable(2, "雀魂离开前台")
        for i, note in enumerate(["不可见", "已点雀魂标题栏", "不可见", "不可见"]):
            self.w.focus_attempt(5 + i * 3, note)
        self.feed(scene(), 16, 3)
        for row in [self.rows()[0], self.rows("gap")[0]]:
            self.assertEqual(row["reason"].count("已点雀魂标题栏"), 1)

    def test_away_clip_immediately_supersedes_blocker_and_rearms_after_two_table_frames(self):
        def layer(name):
            return Analysis(Observation(status=name, settlement=Settlement(name, (1, 2))), {})

        self.feed(scene(), 0, 3)
        self.feed(Analysis(Observation(modal=True), {}), 1.5, 12)
        self.assertEqual(self.rows()[0]["type"], "page")
        self.feed(layer(RESUME), 7.5, 1)
        self.assertEqual(self.rows()[-1]["type"], "away")
        self.w.press(7.75, RESUME, "")
        self.feed(layer(RESUME), 8, 14)
        self.feed(scene(), 15, 1)
        self.feed(layer(RESUME), 15.5, 12)
        self.assertEqual(len(self.rows()), 2)
        self.feed(scene(), 21.5, 9)
        self.assertTrue(self.clip(1)["end"])
        self.assertTrue(any(e.get("press") == RESUME for _, e in self.clip(1)["events"]))
        self.feed(layer(RESUME), 26, 2)
        self.feed(layer(OFFLINE), 27, 13)
        self.assertEqual([i["type"] for i in self.rows()], ["page", "away", "away", "offline"])

    def test_long_focus_loss_saves_only_verified_lead_in_without_waiting_for_return(self):
        self.feed(scene(), 0, 18)
        self.w.unavailable(9, "雀魂离开前台")
        for t in (12, 15, 18):
            self.w.focus_attempt(t, "切回请求暂未生效")
        self.assertFalse(self.rows())
        self.w.focus_attempt(21, "切回请求暂未生效")
        self.assertEqual([i["type"] for i in self.rows()], ["focus"])
        before = self.clip()
        self.assertIn("切回请求暂未生效", before["info"]["reason"])
        self.assertEqual(before["frames"][-1][0], -12500)
        self.assertEqual(before["frames"][0][0], -21000)
        self.assertTrue(before["end"])
        self.w.check_capture(9000)
        self.w.focus_attempt(7348, "已请求还原最小化窗口")
        self.pic[:] = 110
        self.feed(scene(draw=True), 7349, 7)
        (gap,) = self.rows("gap")
        self.assertIn("请求切回 5 次", gap["reason"])
        self.assertEqual(gap["duration"], 7340)
        self.assertEqual([i["type"] for i in self.rows()], ["focus", "turn"])
        after = self.clip(1)
        self.assertGreaterEqual(after["frames"][0][0], -3100)
        self.assertFalse(any("前台" in e.get("alert", "") for _, e in after["events"]))
        self.assertEqual(self.rec.errors, 0)

    def test_long_unchanged_table_and_ui_gap_are_distinct(self):
        self.feed(scene(), 0, 55)
        self.assertEqual(self.rows()[0]["type"], "table")
        self.assertIn("等候摸牌", self.rows()[0]["reason"])
        self.w.reset("暂停")
        self.feed(scene(), 30, 2)
        self.feed(scene(), 35, 1)
        self.assertEqual(self.rows()[-1]["type"], "capture")

    def test_player_wait_labels_but_does_not_suppress_or_delay_incident(self):
        unknown = Analysis(Observation(status="等待清晰牌桌"), dict(ok=False))
        with patch("desktop.incidents.waiting_for_players", return_value=True):
            self.feed(unknown, 0, 31)
        (row,) = self.rows()
        self.assertIn("等待其他玩家确认", row["reason"])
        self.assertLess(row["duration"], 15)
        self.feed(scene(), 15.5, 8)
        self.assertTrue(self.clip()["end"])
        with patch("desktop.incidents.waiting_for_players", return_value=False):
            self.feed(unknown, 20, 29)
        with patch("desktop.incidents.waiting_for_players", return_value=True):
            self.feed(unknown, 34.5, 2)
        self.assertIn("未识别页面", self.rows()[-1]["reason"])

    def test_silent_guard_survives_changing_readings_and_rearms_after_input(self):
        noise = (scene(remaining=42), scene(remaining=43), Analysis(Observation(), {}))
        for i in range(260):
            self.feed(noise[i % 3], i * 0.5, 1)
        self.assertEqual([r["type"] for r in self.rows()], ["idle"])
        self.w.press(129.9, "过", "")
        for i in range(124):
            self.feed(noise[i % 3], 130 + i * 0.5, 1)
        self.assertEqual([r["type"] for r in self.rows()], ["idle", "idle"])

    def test_long_client_riichi_sequence_needs_no_assistant_clicks(self):
        for i in range(9):
            self.feed(
                scene(
                    "123456789"[:i] + "m" if i else "",
                    remaining=42 - 4 * i,
                    riichi=(True, False, False, False),
                ),
                i * 10,
                20,
            )
        self.assertFalse(self.rows())

    def test_stopped_gui_saves_prior_frames_before_it_resumes(self):
        self.feed(scene(), 0, 12)
        self.rec.trace("check_capture", self.w.heartbeat + 4.9)
        self.assertEqual(self.rows(), [])
        self.rec.trace("check_capture", self.w.heartbeat + 5.2)
        self.rec.trace("check_capture", self.w.heartbeat + 12)
        self.assertEqual(self.rows()[0]["type"], "capture")
        self.assertEqual(len(self.clip()["frames"]), 12)
        self.feed(scene("1p"), 72, 10)
        self.assertEqual(len(self.rows()), 1)
        clip = self.clip()
        self.assertTrue(clip["end"])
        self.assertLess(clip["frames"][0][0], -5000)
        self.assertGreater(clip["frames"][-1][0], 60000)

    def test_black_client_preserves_valid_frames_only_and_recovery(self):
        self.feed(scene(), 0, 8)
        self.w.blank(4)
        self.assertEqual(self.rows(), [])
        self.w.blank(6.6)
        self.w.blank(10)
        self.assertEqual([r["type"] for r in self.rows()], ["capture"])
        first = self.clip()
        self.assertEqual(len(first["frames"]), 8)
        self.assertLessEqual(first["frames"][-1][0], -3000)
        self.feed(scene(), 10.5, 10)
        self.assertEqual(len(self.rows()), 1)
        self.assertGreater(self.clip()["frames"][-1][0], 6000)
        self.assertTrue(self.clip()["end"])

    def test_reward_pixels_survive_title_failure_without_using_a_stale_target(self):
        from recognition.reader import TableReader
        from recognition.settlement import read_settlement

        page = Path(__file__).resolve().parents[2] / "validation/settlement/reward.png"
        full = cv2.imdecode(np.frombuffer(page.read_bytes(), np.uint8), 1)[23:]
        self.assertEqual(read_settlement(full).action, "获得奖励")
        damaged = full.copy()
        damaged[190:265, 836:965] = 0
        self.assertIsNone(read_settlement(damaged))
        reader = TableReader()
        try:
            obs = reader.read(damaged, 1)
            self.assertFalse(obs.settlement)
            self.pic = cv2.resize(damaged, (960, 505))
            self.feed(Analysis(obs, dict(ok=False)), 1, 35)
            self.assertEqual(self.rows()[0]["type"], "page")
            self.assertFalse(self.rows("page"))
            self.assertGreater(len(self.clip()["frames"]), 12)
        finally:
            reader.close()

    def test_size_rotation_preserves_unrelated_files_and_summary(self):
        root = self.home / "incidents"
        root.mkdir()
        (root / "notes.html").write_text("keep")
        self.feed(scene(draw=True), 0, 9)
        self.w.reset("关闭")
        first = root / self.rows()[0]["clip"]
        self.w.clips.limit = int(first.stat().st_size * 1.45)
        self.feed(scene(draw=True), 11, 9)
        self.w.reset("关闭")
        second = root / self.rows()[1]["clip"]
        self.assertEqual((root / "notes.html").read_text(), "keep")
        self.assertFalse(first.exists())
        self.assertTrue(second.exists())
        with patch("builtins.print") as output:
            show_incidents(self.rows(), self.home)
        self.assertIn(str(second.name), str(output.call_args_list))
        self.assertEqual(self.rec.errors, 0)

    def test_debug_sampling_independent_of_glare_pause_and_f8(self):
        class Pointer:
            def arm(self):
                return True

            def restore(self):
                pass

            def disarm(self):
                pass

        self.now = 0.0
        self.rect = (1, 0, 0, 640, 360)
        controller = Autoplay(Pointer(), locate=lambda: self.rect, clock=lambda: self.now)
        calls = []
        session = Session(
            StubPipeline(),
            StubView(),
            player=controller,
            debug=self.rec,
            locate=lambda: self.rect,
            clock=lambda: self.now,
            grab=lambda rect: calls.append(rect) or self.pic,
        )
        try:
            session.review()
            session.capture_extra()
            self.assertFalse(calls)
            session.set_automatic(True)
            session.pending = True
            for i in range(9):
                self.now = i * 0.5
                session.capture_extra()
                self.rec.queue.join()
            self.assertTrue(session.record.isActive())
            self.assertFalse(session.clip.frames)
            self.assertEqual(len(calls), 9)
            self.assertEqual(self.rows()[0]["type"], "analysis")
            session.set_paused(True)
            self.now += 4
            session.capture_extra()
            self.assertEqual(len(calls), 9)
            session.set_paused(False)
            session.set_automatic(False)
            session.capture_extra()
            self.assertFalse(session.record.isActive())
            self.assertEqual([r["automatic"] for r in self.rows("mode")], [True, False])
            session.set_debug(False)
            session.set_automatic(True)
            session.capture_extra()
            self.assertEqual(len(calls), 9)
            self.assertEqual([r["automatic"] for r in self.rows("mode")], [True, False])
            session.set_debug(True)
            self.assertEqual([r["automatic"] for r in self.rows("mode")], [True, False, True])
            with patch("builtins.print") as out:
                show_incidents(self.rows("mode"), self.home)
            self.assertIn("仅提示", str(out.call_args_list))
        finally:
            session.debug = None
            session.close()


class CoveredChoice(unittest.TestCase):
    def test_countdown_is_not_a_lone_combination_tile_at_15_scales(self):
        from recognition.choices import countdown, read_choices

        assets = Path(__file__).resolve().parents[2] / "validation"
        pair = cv2.imdecode(
            np.frombuffer((assets / "details/countdown.png").read_bytes(), np.uint8), 1
        )
        hand = [(271, 866, 86, 135)]
        for strip, box in zip(np.vsplit(pair, 2), ((1467, 721, 58, 89), (1463, 720, 62, 92))):
            table = np.zeros((1009, 1920, 3), np.uint8)
            table[693:846, 1432:1680] = strip
            for width in (
                640,
                800,
                960,
                1024,
                1152,
                1280,
                1366,
                1440,
                1536,
                1600,
                1680,
                1920,
                2048,
                2560,
                3840,
            ):
                scale = width / 1920
                pic = cv2.resize(
                    table, (width, round(1009 * scale)), interpolation=cv2.INTER_AREA
                )
                boxes, row = (tuple(round(a * scale) for a in b) for b in (box, hand[0]))
                self.assertTrue(countdown(pic), width)
                self.assertEqual(read_choices(pic, [boxes], [row], 1010 * scale), ((), False))
            # Losing the + sign or replacing it with a solid yellow plaque
            # must leave the original unresolved candidate in place.
            for color in ((0, 0, 0), (65, 183, 249)):
                changed = table.copy()
                changed[759:805, 1542:1579] = color
                self.assertFalse(countdown(changed))
                self.assertEqual(read_choices(changed, [box], hand, 1010), ((), True))
            # Even with a real timer beside it, an upright face is not a digit.
            x, y, w, h = box
            table[y : y + h, x : x + w] = 206
            self.assertEqual(read_choices(table, [box], hand, 1010), ((), True))

    def test_real_popup_reads_all_three_pairs_with_the_red_five(self):
        from recognition.table import recognize_frame

        assets = Path(__file__).resolve().parents[2] / "validation"

        def load_image(path):
            return cv2.imdecode(np.frombuffer((assets / path).read_bytes(), np.uint8), 1)

        frame = load_image("frames/chi.png")[23:]
        frame[596:809, 590:1335] = load_image("details/chi-three.png")
        for w in (960, 1280, 1440, 1600, 1680, 1920):
            pic = cv2.resize(frame, (w, round(1009 * w / 1920)), interpolation=cv2.INTER_AREA)
            result = recognize_frame(pic)
            self.assertFalse(result["choice_uncertain"])
            self.assertEqual(
                [c.tiles for c in result["choices"]], [("4p", "0p"), ("0p", "7p"), ("7p", "8p")]
            )

    def test_disagreement_after_pass_requires_two_fresh_reads_of_the_exact_draw(self):
        b = Board(
            "46m3456p2348s777z8s",
            seat="S",
            round="E",
            hand_number=4,
            honba=0,
            remaining=20,
            dora="8p1m",
            actions=("立直", "过"),
        )
        old = read(b, indices=(5,), tile="6p", strategy="日麻规则", declinedReach=True)
        after = replace(b, actions=())
        for board in (
            after,
            replace(after, remaining=19),
            replace(after, dora="8p2m"),
            replace(after, warnings=(Issue("river", 2),)),
        ):
            p = Planner()
            p.observe(old, SIZE, 0)
            s = p.observe(old, SIZE, 0.45)
            self.assertEqual(s.label, "过")
            p.sent(s, 0.6)
            a = read(board, indices=(2,), tile="3p", strategy="JianYangAI")
            self.assertIsNone(p.observe(a, SIZE, 1.2))
            self.assertFalse(p.preview(a).continuation)
            other = replace(a, reply=dict(a.reply, strategy="日麻规则"))
            self.assertIsNone(p.observe(other, SIZE, 1.5))
            self.assertIsNone(p.observe(a, SIZE, 1.9))
            step = p.observe(a, SIZE, 2.3)
            if board is after:
                self.assertEqual((step.label, step.move.tile), ("舍牌", "3p"))
                self.assertFalse(step.retry_eligible)
            else:
                self.assertIsNone(step)

    def test_three_chi_options_cover_last_rows_but_not_opposing_river(self):
        b = Board(
            "7m440678p123678s",
            round="E",
            seat="E",
            hand_number=1,
            honba=0,
            rivers=(
                "34z1m5z4m9p2m8s5m6p9m56z88s9m",
                "34425z97m1z1s13881m71p",
                "24657z2s1p1z1p63232m",
                "7s9m8p67z23m5s1p22z1m313z6p",
            ),
            calls=("", "9999s", "", "456678m"),
            dora="5s9p",
            actions=("吃", "过"),
            last=Discard(3, "6p"),
            remaining=7,
        )
        old = read(b, "吃", (3, 5), None, followTile="7m")
        overlay = menu(old, [("4p", "0p"), ("0p", "7p"), ("7p", "8p")])
        board = replace(
            overlay.observation.board,
            rivers=("34z1m5z4m9p9m3z4p5m5z", *b.rivers[1:]),
            warnings=(Issue("river", 0, (6, 7, 9)), Issue("count")),
        )
        for test in (
            board,
            replace(board, remaining=6),
            replace(board, dora="1s9p"),
            replace(board, rivers=(*board.rivers[:3], "5p")),
            replace(board, warnings=(Issue("count"),)),
            replace(board, warnings=board.warnings + (Issue("meld", 1),)),
            replace(board, warnings=(Issue("river", 0, (5,)), Issue("count"))),
        ):
            current = replace(overlay, observation=replace(overlay.observation, board=test))
            p = Planner()
            self.assertIsNone(p.observe(current, SIZE, 0))
            p.observe(old, SIZE, 0.5)
            p.sent(p.observe(old, SIZE, 0.95), 1)
            self.assertIsNone(p.observe(current, SIZE, 1.6))
            result = p.observe(current, SIZE, 2)
            if test is board:
                self.assertEqual(result.label, "组合")
                self.assertEqual(p.preview(current).selection.tiles, ("0p", "7p"))
            else:
                self.assertIsNone(result)
