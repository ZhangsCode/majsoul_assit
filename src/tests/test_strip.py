"""Top strip regressions, without a live client or an input driver."""

import os
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from presentation import strip
from presentation.markers import Markers, paint
from PyQt5.QtCore import QAbstractAnimation, Qt
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QApplication


class StripTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.wait = dict(
            ok=True,
            action="等待",
            indices=[],
            marks={},
            boxes=[],
            round="E",
            handNumber=2,
            seat="W",
            remaining=38,
            strategy="Mortal 本地",
            strategyNote="等待操作",
            autoNote="自动 · F8 关闭  等候摸牌",
        )
        self.play = dict(
            self.wait,
            action="打",
            name="七万",
            reason="模型选择摸切",
            strategyNote="3张切法待核，8种组合均同选",
            shanten=1,
            total=16,
            kinds=5,
            doraNames=["九筒"],
            doraCount=1,
        )

    def test_no_empty_columns_or_truncated_fallback(self):
        short = strip.layout(self.wait, True, 1750)
        self.assertEqual(short[1][1:4], (0, 0, 0))
        self.assertEqual(short[0][5].text, "Mortal")
        long = strip.layout(self.play, True, 1750)
        self.assertGreater(sum(long[1]), sum(short[1]))
        self.assertEqual(long[0][1].text, "摸切")
        self.assertIn("8组切法一致", long[0][5].text)
        note = "上家牌河第11张、对家副露待核"
        rule = dict(
            self.play,
            strategy="日麻规则",
            strategyNote=note,
            reason="保持门清，同时保留三色同顺和两面听牌",
        )
        for width in (640, 720, 1280, 1920):
            parts, spans, fit = strip.layout(rule, True, width)
            self.assertIn(note, parts[5].text)
            self.assertEqual(parts[1].text, rule["reason"])
            self.assertLessEqual(sum(spans) + (strip.PAD + 4) * fit, width + 1e-6)
        self.assertEqual(strip.labels(rule, False)[1].text, "")

    def test_preserve_sampled_disagreement_source_and_followup(self):
        data = dict(
            self.play,
            action="吃",
            name="七八九索",
            followName="八筒",
            source="上家打九索",
            reason="模型选择鸣牌",
            strategyNote="抽样16种切法分歧 · 取最大评分损失最小的舍牌",
        )
        words = [label.text for label in strip.labels(data, True)]
        self.assertIn("打八筒", words[0])
        self.assertEqual(words[1], "上家打九索")
        self.assertIn("抽样16组分歧", words[5])
        self.assertIn("F8 关闭", words[-1])
        self.assertEqual(data["reason"], "模型选择鸣牌")

    def test_interrupt_animation_from_visible_position_and_clear(self):
        markers = Markers()
        self.addCleanup(markers.close)
        rect = (1, 0, 0, 1440, 810)
        markers.present(rect, self.wait, True, True)
        old = markers.current
        markers.present(rect, self.play, True, True)
        self.assertEqual(markers.motion.state(), QAbstractAnimation.Running)
        markers.motion.setCurrentTime(strip.MOTION_MS // 2)
        mid = markers.current
        self.assertLess(sum(old), sum(mid))
        self.assertLess(sum(mid), sum(markers.line[1]))
        self.assertEqual(markers.item["action"], "打")
        markers.mode("自动 · F8 关闭  正在核对落点")
        self.assertEqual(markers.current, mid)
        self.assertEqual(markers.motion.currentTime(), strip.MOTION_MS // 2)
        status = dict(self.wait, action="状态", message="手牌待确认")
        markers.present(rect, status, False, False)
        self.assertEqual(markers.start_widths, mid)
        self.assertEqual(markers.line[0][0].text, "手牌待确认")
        markers.motion.setCurrentTime(strip.MOTION_MS)
        self.assertEqual(markers.current, markers.line[1])
        markers.present(rect, self.play, True, True)
        markers.clear()
        self.assertEqual(markers.motion.state(), QAbstractAnimation.Stopped)
        self.assertIsNone(markers.current)
        self.assertIsNone(markers.item)
        self.assertFalse(markers.isVisible())

    def test_animation_changes_only_top_pixels(self):
        play = dict(self.play, indices=[0], boxes=[(482, 450, 52, 78)])
        start = strip.layout(self.wait, True, 1400)[1]
        line = strip.layout(play, True, 1400)
        widths = []
        for i in range(11):
            image = QImage(960, 540, QImage.Format_ARGB32)
            image.fill(Qt.transparent)
            painter = QPainter(image)
            try:
                paint(
                    painter,
                    (960, 540),
                    play,
                    line=line,
                    current=strip.blend(start, line[1], i / 10),
                )
            finally:
                painter.end()
            if i == 0:
                below = image.copy(0, 17, 960, 523)
            self.assertEqual(image.copy(0, 17, 960, 523), below)
            widths.append(sum(image.pixelColor(x, 7).alpha() > 0 for x in range(960)))
        self.assertEqual(widths, sorted(widths))
        self.assertGreater(widths[-1], widths[0])
