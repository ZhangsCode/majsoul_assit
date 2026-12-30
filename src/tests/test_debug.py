"""No live windows or Windows input. Replay foreground observations and receipts."""

from collections import Counter
from contextlib import redirect_stdout
from dataclasses import replace
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import numpy as np
from core.contracts import Analysis, Observation, Settlement
from desktop.debug import Recorder, issue, masked, MORTAL
from desktop.session import Session
from tools.debug_report import (
    compare,
    compare_session,
    display,
    discard_readbacks,
    load,
    report,
    regions,
    response_windows,
    image_status,
)
from test_mortal import draw, incoming


def sample(b=None, origin=MORTAL):
    return Analysis(
        Observation(b or draw()),
        dict(
            ok=True,
            action="打",
            indices=[13],
            tile="1p",
            strategy=origin,
            strategyNote="可见牌待核",
        ),
    )


class TestDebug(unittest.TestCase):
    def test_jianyang_forecasts_use_observed_waits_once_and_stop_at_engine_change(self):
        rows = []
        seen = []

        def append(n, kind="frame", engine="jianyang"):
            if kind == "click":
                rows.append(
                    dict(id=n, kind=kind, engine=engine, frame=n - 1, reply=sample().reply)
                )
            else:
                state = replace(draw(), remaining=70 - n).to_wire()
                rows.append(
                    dict(
                        id=n,
                        kind=kind,
                        engine=engine,
                        state=state,
                        reply=dict(ok=kind == "frame", action="等待"),
                    )
                )

        for n in range(1, 13):
            if n in (3, 6, 12):
                append(n, "click")
            elif n == 4:
                append(n, "unread")
            else:
                append(n, engine="rules" if n == 8 else "jianyang")

        def decide(b):
            seen.append(b.remaining)
            return sample(b, "JianYangAI").reply

        counts, _ = compare(rows, decide, "jianyang", reset=lambda: seen.append("reset"))
        self.assertEqual(counts["total"], 3)
        self.assertEqual(seen, [69, 68, 65, "reset", 61, 60, 59])

    def test_switched_engine_rates_follow_real_submissions(self):
        from core.contracts import Issue

        r = Recorder(self.home)
        r.enable(True)
        for key, origin in (
            ("mortal", MORTAL),
            ("jianyang", "JianYangAI"),
            ("jianyang", "日麻规则"),
            ("rules", "日麻规则"),
        ):
            board = draw()
            if key == "jianyang" and origin == "日麻规则":
                board = replace(board, warnings=(Issue("meld", 1), Issue("river", 2, (14,))))
            a = sample(board, origin)
            r.record(key, a, 1, self.frame, automatic=True, control="复核舍牌")
            r.clicked("舍牌", a)
        self.assertIn("日麻规则 1/1", r.summary())
        self.assertIn("JianYangAI 1/2", r.summary("jianyang"))
        self.assertIn("Mortal 1/1", r.summary("mortal"))
        r.close()
        rows = load(self.home)[1]
        self.assertEqual(report(rows, "mortal")[0], Counter(mortal=1))
        self.assertEqual(report(rows, "jianyang")[0], Counter(jianyang=1, other=1, fallback=1))
        self.assertEqual(report(rows, "rules")[0], Counter(rules=1))
        self.assertEqual(len(list(discard_readbacks(rows, "jianyang"))), 2)
        frame = next(row for row in rows if row["kind"] == "fallback")
        self.assertEqual(frame["control"], "复核舍牌")
        self.assertEqual(regions(frame), ["下家副露", "对家牌河"])
        counts, _ = compare(rows, lambda b: sample(b, "JianYangAI").reply, "jianyang")
        self.assertEqual((counts["total"], counts["original"], counts["replay"]), (2, 1, 2))
        with redirect_stdout(StringIO()) as output:
            display(rows, self.home)
        self.assertIn("JianYangAI  独立自动提交  1/2", output.getvalue())
        self.assertIn("涉及下家副露待核 1 次", output.getvalue())

    def test_prompt_cannot_cross_engines_or_trigger_online_replay(self):
        from unittest.mock import patch

        state = dict(remaining=52, actions=["吃", "过"])
        one = dict(
            id=1, kind="frame", automatic=True, state=state, verified=["吃"], engine="jianyang"
        )
        two = dict(one, id=2, engine="mortal")
        rows = [one, two, dict(id=3, kind="click", engine="mortal", frame=2)]
        self.assertEqual([w[0] for w in response_windows(rows, "jianyang")], ["open"])
        self.assertEqual([w[0] for w in response_windows(rows)], ["submitted"])
        with patch("decision.engine.JsonEngine") as backend, redirect_stdout(StringIO()):
            compare_session([dict(rows[-1], engine=key) for key in ("akagi", "custom")])
            backend.assert_not_called()

    def test_unread_flash_is_not_acknowledgement_and_locked_meld_is_recorded(self):
        from core.contracts import Issue

        r = Recorder(self.home)
        r.enable(True)
        a = sample()
        r.record("mortal", a, 1, self.frame, automatic=True)
        r.clicked("舍牌", replace(a, continuation=True))
        flash = Analysis(Observation(draw(tile="2m")), dict(ok=False, message="牌形已完成"))
        r.record("mortal", flash, 1.5, self.frame, automatic=True)
        r.record("mortal", a, 4.2, self.frame, automatic=True)
        b = replace(draw(), riichi=(True, False, False, False), warnings=(Issue("meld", 1),))
        locked = Analysis(Observation(b), dict(ok=False, message="已立直，停止提示"))
        r.record("mortal", locked, 5, self.frame, automatic=True)
        r.close()
        rows = load(self.home)[1]
        self.assertEqual(report(rows)[0], Counter(chain=1, unread=1, stalled=1, unclear=1))
        self.assertEqual(next(t["receipt"] for t in rows if t["kind"] == "stalled"), 3)

    def test_follow_up_inherits_exact_strategy_only_after_pass(self):
        from execution.planner import Planner
        from test_execution import SIZE, read

        for button, flag in (("立直", "declinedReach"), ("杠", "declinedKan")):
            for strategy in (MORTAL, "日麻规则"):
                p = Planner()
                b = draw(actions=(button, "过"))
                a = read(b, indices=[13], tile="1p", strategy=MORTAL, **{flag: True})
                c = read(draw(), indices=[13], tile="1p", strategy=strategy)
                for t, frame, label in ((0, a, "过"), (1, c, "舍牌")):
                    self.assertIsNone(p.observe(frame, SIZE, t))
                    step = p.observe(frame, SIZE, t + 0.31)
                    self.assertEqual(step.label, label)
                    p.sent(step, t + 0.42)
                self.assertEqual(p.pending.can_retry, strategy == MORTAL)
                self.assertIsNone(p.observe(c, SIZE, 2.65, pointer_clear=True, timer=1))
                for t in (3.94, 4.27):
                    step = p.observe(c, SIZE, t, pointer_clear=True, timer=(1 << 350) - 1)
                if strategy == MORTAL:
                    self.assertTrue(step and step.retry)
                    self.assertEqual(step.move.strategy, MORTAL)
                else:
                    self.assertIsNone(step)

    def test_readback_ignores_warning_and_does_not_cross_round_or_input(self):
        b = draw().to_wire()
        stamp = "2026-12-20T23:24:"

        def state(i, t, **changes):
            return dict(
                id=i, kind="frame", state=dict(b, **changes), reply=dict(ok=True), time=stamp + t
            )

        click = dict(
            id=2, kind="chain", frame=1, label="舍牌", reply=dict(tile="1p"), time=stamp + "43"
        )
        start = [
            state(1, "42"),
            click,
            state(3, "44", rivers=["9s", "", "", ""], warnings=[{"kind": "river"}]),
        ]
        end = state(4, "55", rivers=["1p", "", "", ""], riichi=[True, False, False, False])
        end["reply"] = dict(ok=False, message="已立直，停止提示")
        self.assertEqual(list(discard_readbacks(start + [end])), [(2, "1p", "1p", 4, 12.0)])
        for boundary in (
            state(5, "45", honba=1),
            dict(id=5, kind="click"),
            dict(id=5, kind="stop"),
        ):
            self.assertEqual(
                list(discard_readbacks(start + [boundary, end])), [(2, "1p", None, None, None)]
            )
        journal = state(
            6,
            "46",
            history=dict(
                ordered=True,
                events=b["history"]["events"] + [dict(kind="discard", seat=0, tiles="2s", step=2)],
            ),
        )
        self.assertEqual(list(discard_readbacks(start + [journal])), [(2, "1p", "2s", 6, 3.0)])

    def test_retry_logged_separately_and_clock_requires_color_gradient(self):
        from execution.visual import turn_timer

        im = np.zeros((1009, 1920, 3), np.uint8)
        self.assertIsNone(turn_timer(im))
        im[721:805, 1420:1460] = (91, 194, 245)
        self.assertIsNone(turn_timer(im))
        im[721:805, 1420:1460, 1] = np.linspace(220, 153, 84, dtype=np.uint8)[:, None]
        self.assertTrue(turn_timer(im))
        r = Recorder(self.home)
        r.enable(True)
        a = sample()
        r.record("mortal", a, 1, self.frame, automatic=True)
        r.clicked("舍牌", a)
        r.clicked("补点舍牌", replace(a, continuation=True))
        r.close()
        rows = load(self.home)[1]
        self.assertEqual(report(rows)[0], Counter(mortal=1, retry=1))
        self.assertEqual(rows[-2]["receipt"], 3)

    def test_retry_flat_target_requires_clock_motion_and_exact_original_action(self):
        from execution.planner import Planner
        from test_execution import SIZE, read

        b = draw()
        a = read(b, indices=[13], tile="1p")
        different = read(b, indices=[0], tile="1m")
        for case in ("expired", "frozen", "unclear", "changed", "ordinary"):
            p = Planner()
            self.assertIsNone(p.observe(a, SIZE, 0))
            s = p.observe(a, SIZE, 0.35)
            self.assertIsNotNone(s, p.note)
            p.sent(s, 0.45)

            def see(t, timer, action=a):
                return p.observe(
                    action, SIZE, t + 0.45, pointer_clear=case != "unclear", timer=timer
                )

            self.assertIsNone(see(1.15, 1))
            value = 1 if case == "frozen" else (1 << 350) - 1
            self.assertIsNone(see(2.4, value, different if case == "changed" else a))
            result = see(7.2 if case == "expired" else 2.82, value)
            if case == "ordinary":
                self.assertTrue(result and result.retry and result.confirm, p.note)
                self.assertEqual(result.point, s.point)
                p.sent(result, 3.35)
                self.assertIsNone(see(3.35, 1))
                self.assertIsNone(see(3.75, 1))
            else:
                self.assertIsNone(result)

    def test_stalled_submission_once_per_receipt_not_counted_as_another_click(self):
        r = Recorder(self.home)
        r.enable(True)
        a = sample()
        r.record("mortal", a, 0, self.frame, automatic=True)
        r.clicked("舍牌", a)
        r.queue.join()
        for t in (0.2, 1.8, 3.2, 4.5):
            r.record("mortal", a, t, self.frame, automatic=True)
        b = sample(replace(draw(), remaining=63))
        r.record("mortal", b, 5, self.frame, automatic=True)
        r.clicked("舍牌", b)
        r.record("mortal", a, 5.6, self.frame, automatic=True)
        r.record("mortal", b, 9, self.frame, automatic=True)
        r.close()
        rows = load(self.home)[1]
        self.assertEqual(report(rows)[0], Counter(mortal=2, stalled=1))
        stalled = next(x for x in rows if x["kind"] == "stalled")
        self.assertTrue((self.home / stalled["image"]).exists())
        self.assertEqual(stalled["receipt"], 3)
        self.assertEqual(r.errors, 0)

    def test_short_deal_delay_only_on_initial_dealer_discard(self):
        class Host:
            deal_at = None

        host = Host()
        self.assertTrue(Session._dealing(host, sample(), 0))
        self.assertFalse(Session._dealing(host, sample(), 0.65))
        self.assertFalse(Session._dealing(host, sample(draw(actions=("流局", "过"))), 1))
        self.assertFalse(Session._dealing(host, sample(incoming()), 1.1))
        self.assertFalse(Session._dealing(host, sample(replace(draw(), remaining=65)), 1.2))

    def test_compare_skips_chain_and_does_not_silently_count_unavailable_frames(self):
        old = sample().reply
        fallback = sample(origin="日麻规则").reply
        rows = [dict(id=1, kind="frame", state=draw().to_wire())]
        for i, action in enumerate([old, fallback, old, old, old], 2):
            rows.append(
                dict(id=i, kind="click", engine="mortal", frame=1 if i < 6 else -1, reply=action)
            )
        rows.append(dict(id=7, kind="chain", engine="mortal", frame=1, reply=old))
        answers = iter((old, old, dict(old, tile="2p"), fallback))
        counts, issues = compare(rows, lambda b: next(answers))
        self.assertEqual(
            [
                counts[k]
                for k in (
                    "total",
                    "original",
                    "replay",
                    "changed",
                    "recovered",
                    "lost",
                    "missing",
                )
            ],
            [5, 4, 3, 1, 1, 1, 1],
        )
        self.assertEqual([i for i, _ in issues], [4, 5, 6])
        self.assertEqual(report(rows)[0]["other"], 1)

    def test_partial_camera_failure_no_pixels_and_distinct_lost_start(self):
        r = Recorder(self.home)
        r.enable(True)
        r.fault("画面过期")
        r.fault("画面过期")
        r.record("mortal", sample(), 1, self.frame)
        b = draw()
        bad = sample(replace(b, history=replace(b.history, opening=None)), "日麻规则")
        r.record("mortal", bad, 2, self.frame)
        r.clicked("舍牌", bad)
        r.close()
        rows = load(self.home)[1]
        self.assertEqual(report(rows)[0]["unread"], 1)
        self.assertNotIn("image", rows[1])
        self.assertTrue(rows[-2]["lost_opening"])
        self.assertIn("中途丢失起手", next(iter(report(rows)[1])))

    def setUp(self):
        path = TemporaryDirectory()
        self.addCleanup(path.cleanup)
        self.home = Path(path.name)
        self.frame = np.full((400, 720, 3), 182, np.uint8)

    def test_off_creates_no_files_and_mask_does_not_touch_capture(self):
        r = Recorder(self.home)
        r.record("mortal", sample(), 1, self.frame)
        r.close()
        self.assertFalse(list(self.home.iterdir()))
        image = np.full((1009, 1920, 3), 186, np.uint8)
        cut = masked(image)
        for x, y in ((92, 368), (1790, 375), (480, 782), (1401, 155)):
            self.assertEqual(cut[y, x].sum(), 0)
        self.assertTrue((image == 186).all())
        self.assertTrue((cut[501, 729] == 186).all())

    def test_tag_real_receipts_separately_from_flash_or_follow_up(self):
        r = Recorder(self.home)
        r.enable(True)
        fallback = sample(origin="日麻规则")
        for i in range(6):
            r.record("mortal", fallback, i, self.frame)
        good = sample()
        r.record("mortal", good, 6, self.frame)
        r.clicked("立直", good)
        r.record("mortal", fallback, 7, self.frame, continuation=True)
        r.clicked("舍牌", replace(good, continuation=True))
        r.record("mortal", fallback, 9, self.frame)
        r.clicked("过", fallback)
        r.enable(False)
        r.clicked("过", good)
        r.close()
        self.assertEqual((r.errors, r.dropped), (0, 0))
        key, rows = load(self.home)
        self.assertEqual(load(self.home, key)[1], rows)
        totals, reasons, _, hands = report(rows)
        self.assertEqual(totals, Counter(mortal=1, other=1, chain=1, fallback=2))
        self.assertEqual(reasons, {"可见牌待核": 1})
        self.assertEqual(len(hands), 1)
        self.assertIn("1/2", r.summary())
        self.assertEqual(rows[1]["state"], fallback.observation.board.to_wire())
        self.assertTrue((self.home / rows[1]["image"]).is_file())
        self.assertEqual([e["kind"] for e in rows].count("click"), 2)

    def test_unread_before_frame_and_ignore_locked_draws_settlement_modal(self):
        r = Recorder(self.home)
        r.enable(True)
        r.record("mortal", sample(incoming()), 2, self.frame)
        unread = Analysis(Observation(incoming(), status="没看清谁刚出了牌"), {"ok": False})
        r.record("mortal", unread, 3, self.frame, self.frame)
        for obs in (
            Observation(settlement=Settlement("确认", (5, 4))),
            Observation(modal=True),
            Observation(replace(draw(), riichi=(True, False, False, False))),
        ):
            self.assertEqual(issue(Analysis(obs, dict(ok=False)), "mortal"), ("", ""))
        r.close()
        row = load(self.home)[1][2]
        self.assertEqual(row["kind"], "unread")
        self.assertEqual(row["reason"], "没看清谁刚出了牌")
        for name in ("before", "image"):
            self.assertTrue((self.home / row[name]).is_file())

    def test_rank_sheet_without_center_or_buttons_not_archived(self):
        r = Recorder(self.home)
        r.enable(True)
        partial = replace(draw(), round=None, points=None, remaining=None, dora="")
        r.record("mortal", sample(partial, "日麻规则"), 1, self.frame, self.frame)
        r.close()
        self.assertEqual([x["kind"] for x in load(self.home)[1]], ["start", "stop"])
        self.assertEqual(image_status({"image": "../unknown.png"}, self.home), "无留图")

    def test_seen_prompt_separate_from_receipts_and_incomplete_windows(self):
        def frame(i, buttons, left=69, **kwargs):
            return dict(
                id=i,
                engine="mortal",
                kind="frame",
                automatic=True,
                state=dict(remaining=left, actions=buttons),
                verified=buttons,
                **kwargs
            )

        logs = [
            frame(1, ["吃"]),
            frame(2, ["吃", "过"]),
            dict(kind="click", frame=2),
            frame(4, ["吃"], continuation=True),
            frame(5, []),
            frame(6, ["碰", "过"], 68),
            frame(7, ["荣和"], 67),
            frame(8, [], 67),
            frame(9, ["杠"], 65),
            dict(kind="stop"),
            dict(frame(11, ["吃"]), automatic=False),
            frame(12, ["过"]),
        ]
        self.assertEqual(
            [(s, a["id"], b["id"]) for s, a, b in response_windows(logs)],
            [("submitted", 1, 2), ("closed", 6, 6), ("closed", 7, 7), ("open", 9, 9)],
        )

    def test_rotation_and_write_error_never_stop_the_caller(self):
        keep = self.home / "my-photo.png"
        keep.write_bytes(b"untouched")
        r = Recorder(self.home, 1100000)
        r.enable(True)
        noise = np.random.default_rng(19).integers(0, 255, (240, 400, 3), dtype=np.uint8)
        for i in range(16):
            b = replace(draw(), remaining=69 - i)
            r.record("mortal", sample(b, "日麻规则"), i + 1, noise)
            r.queue.join()
        r.close()
        self.assertEqual(r.errors, 0)
        self.assertEqual(keep.read_bytes(), b"untouched")
        self.assertLess(sum(f.stat().st_size for f in self.home.iterdir()), 1100100)
        self.assertEqual(len([x for x in load(self.home)[1] if x["kind"] == "fallback"]), 16)
        self.assertLess(len(list(self.home.glob("run-*.png"))), 16)
        r = Recorder(keep)
        r.enable(True)
        r.close()
        self.assertGreater(r.errors, 0)

    def test_fallback_delay_has_a_deadline_and_never_delays_wins(self):
        class Host:
            player = None
            fallback_at = None

        host = Host()
        act = sample(replace(draw(), history=None), "日麻规则")
        check = lambda a, t: Session._recovering(host, "mortal", a, t)
        self.assertTrue(check(act, 1))
        self.assertFalse(check(sample(), 1.2))
        self.assertFalse(check(replace(act, reply=dict(act.reply, action="自摸")), 1.25))
        self.assertTrue(check(act, 1.35))
        self.assertFalse(check(act, 1.9))
        self.assertFalse(check(act, 2.3))
        self.assertFalse(Session._recovering(host, "rules", act, 10))
        self.assertFalse(
            check(
                sample(replace(draw(), history=replace(draw().history, opening=None)), "日麻规则"),
                12,
            )
        )
