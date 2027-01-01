"""Replay anonymous result pages through the real reader, scheduler and Qt controller."""

import os
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import cv2
import numpy as np
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
from core.pipeline import Pipeline
from desktop.autoplay import Autoplay
from desktop.session import Session
from presentation.panel import Panel
from recognition.reader import TableReader
from recognition.settlement import read_settlement
from test_autoplay import LocalPad, TestPointer
from tools.build_settlement_features import features

SRC = Path(__file__).resolve().parents[1]
PAGES = SRC.parent / "validation" / "settlement"
WIDTHS = (640, 800, 960, 1024, 1152, 1280, 1366, 1440, 1536, 1600, 1680, 1920, 2048, 2560, 3840)
CASES = (
    ("ranking", "结算确认", 1692, 925),
    ("rank-progress", "结算确认", 1692, 925),
    ("reward", "获得奖励", 970, 233),
    ("bond", "结算确认", 1692, 925),
    ("rematch", "再来一场", 1427, 925),
    ("rematch-dialog", "确认再来一场", 793, 741),
)


def read(path):
    return cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), cv2.IMREAD_COLOR)


class SettlementVision(TestCase):
    def test_short_exposed_meld_near_confirm_with_compression_and_obstructions(self):
        # The lower lip of the tiles is still visible just below the button.
        crop = read(PAGES.parent / "details" / "end-meld.png")
        page = read(PAGES / "ranking.png")[23:].copy()
        page[857:1003, 1280:1829] = crop
        for w in WIDTHS:
            with self.subTest(width=w):
                img = cv2.resize(
                    page, (w, round(1009 * w / 1920)), interpolation=cv2.INTER_AREA
                )
                target = read_settlement(img)
                self.assertIsNotNone(target)
                self.assertEqual(target.action, "结算确认")
        for y1, y2, color in (
            (895, 953, (71, 71, 71)),
            (886, 963, (70, 62, 30)),
            (954, 967, (24, 22, 23)),
            (920, 935, (180, 180, 180)),
        ):
            obscured = page.copy()
            obscured[y1:y2, 1310:1547] = color
            self.assertIsNone(read_settlement(obscured))
        dual = read(PAGES / "rematch.png")[23:]
        rematch = dual.copy()
        rematch[857:1003, 1280:1829] = crop
        self.assertIsNone(read_settlement(rematch))
        page[876:977, 1304:1552] = dual[876:977, 1304:1552]
        self.assertEqual(read_settlement(page).action, "再来一场")

    def test_dim_hand_behind_confirmation_is_not_a_disabled_rematch_button(self):
        pair = read(PAGES.parent / "details" / "end-hand.png")
        page = read(PAGES / "ranking.png")[23:].copy()
        page[857:1003, 1280:1829] = pair
        for w in WIDTHS:
            scaled = cv2.resize(page, (w, round(1009 * w / 1920)), interpolation=cv2.INTER_AREA)
            self.assertEqual(read_settlement(scaled).action, "结算确认", w)
        sheet = read(PAGES / "rematch.png")[23:]
        for color in ((71, 71, 71), (83, 61, 38), (155, 98, 67), (225, 210, 177)):
            blocked = page.copy()
            blocked[886:963, 1310:1547] = color
            self.assertIsNone(read_settlement(blocked), color)
        blocked = page.copy()
        blocked[850:1004, 1310:1547] = 72
        self.assertIsNone(read_settlement(blocked))
        # The replay label must veto even if a layer covers the blue button.
        blocked = sheet.copy()
        blocked[857:1003, 1280:1829] = pair
        self.assertIsNone(read_settlement(blocked))
        page[876:977, 1304:1552] = sheet[876:977, 1304:1552]
        self.assertEqual(read_settlement(page).action, "再来一场")

    def test_pale_title_over_ranking_art_still_requires_both_glyphs_and_button(self):
        band = read(PAGES.parent / "details" / "pale-end.png")
        for name, action in [("ranking", "结算确认"), ("rematch", "再来一场")]:
            page = read(PAGES / (name + ".png"))[23:].copy()
            page[40:126, 840:1040] = band
            for w in WIDTHS:
                scaled = cv2.resize(
                    page, (w, round(w * 1009 / 1920)), interpolation=cv2.INTER_AREA
                )
                target = read_settlement(scaled)
                self.assertIsNotNone(target, (name, w))
                self.assertEqual(target.action, action)
            for y, x in [
                (slice(55, 110), slice(890, 944)),
                (slice(55, 110), slice(944, 995)),
                (slice(883, 962), slice(1550, 1820)),
            ]:
                masked = page.copy()
                masked[y, x] = 0
                self.assertIsNone(read_settlement(masked))
            page[40:126, 840:1040] = (239, 240, 248)
            self.assertIsNone(read_settlement(page))

    def test_features_come_from_reviewed_crops(self):
        with np.load(SRC / "recognition/settlement_features.npz", allow_pickle=False) as saved:
            expected = features()
            self.assertEqual(set(saved.files), set(expected))
            for key, image in expected.items():
                np.testing.assert_array_equal(saved[key], image)

    def test_client_and_title_bar(self):
        for name, label, x, y in CASES:
            image = read(PAGES / (name + ".png"))
            for top in (23, 0):
                for w in WIDTHS:
                    with self.subTest(name=name, width=w, top=top):
                        scale = w / 1920
                        pic = cv2.resize(
                            image[top:],
                            (w, round((1032 - top) * scale)),
                            interpolation=cv2.INTER_AREA,
                        )
                        target = read_settlement(pic)
                        self.assertIsNotNone(target)
                        self.assertEqual(target.action, label)
                        self.assertAlmostEqual(
                            target.point[0], x * scale, delta=4 * max(scale, 1)
                        )
                        self.assertAlmostEqual(
                            target.point[1], (y + 23 - top) * scale, delta=4 * max(scale, 1)
                        )

    def test_widescreen_client(self):
        for name, label, x, y in CASES:
            image = read(PAGES / (name + ".png"))[23:]
            for w, h in ((1280, 720), (1920, 1080)):
                for stretch in (True, False):
                    margin = 0 if stretch else round((1920 - 1009 * w / h) / 2)
                    pic = cv2.resize(
                        image[:, margin : 1920 - margin], (w, h), interpolation=cv2.INTER_AREA
                    )
                    target = read_settlement(pic)
                    self.assertIsNotNone(target, (name, w, stretch))
                    self.assertEqual(target.action, label)
                    self.assertAlmostEqual(
                        target.point[0], (x - margin) * w / (1920 - 2 * margin), delta=5
                    )
                    self.assertAlmostEqual(target.point[1], y * h / 1009, delta=5)

    def test_reject_obstructions_and_other_dialogs(self):
        for name, boxes in {
            "ranking": [(890, 78, 993, 133), (1649, 922, 1738, 972)],
            "rematch": [(1305, 904, 1549, 989), (1350, 922, 1510, 972), (1570, 904, 1816, 989)],
            "rematch-dialog": [
                (870, 224, 1055, 284),
                (845, 538, 1084, 585),
                (651, 728, 936, 799),
                (982, 728, 1267, 799),
            ],
            "reward": [(810, 211, 1130, 298)],
        }.items():
            source = read(PAGES / (name + ".png"))
            self.assertIsNone(read_settlement(source // 3))
            for left, top, right, bottom in boxes:
                pic = source.copy()
                pic[top:bottom, left:right] = 0
                self.assertIsNone(read_settlement(pic), (name, left, top))
        for path in (PAGES.parent / "frames").glob("*.png"):
            self.assertIsNone(read_settlement(read(path)[23:]), path.name)

    def test_rewards_cover_buttons_and_score_art_is_optional(self):
        normal = read(PAGES / "ranking.png")
        normal[156:900, :] = 0
        self.assertEqual(read_settlement(normal).action, "结算确认")
        reward = read(PAGES / "reward.png")
        reward[900:] = read(PAGES / "rematch.png")[900:]
        self.assertEqual(read_settlement(reward).action, "获得奖励")


class SettlementFlow(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.images = [read(PAGES / (name + ".png"))[23:] for name, *_ in CASES]

    def setUp(self):
        self.pad = LocalPad()
        self.addCleanup(self.pad.close)
        self.mouse = TestPointer(self.pad)
        self.panel = Panel("test")
        self.addCleanup(self.panel.close)
        self.panel.markers.present = lambda *args: None
        self.engine = Mock()
        self.rect = (987, 110, 23, 1920, 1009)
        self.live = self.images[0]
        self.now = 1.0
        args = dict(
            locate=lambda: self.rect, grab=lambda rect: self.live, clock=lambda: self.now
        )
        self.player = Autoplay(self.mouse, **args)
        self.player.changed.connect(self.panel.automatic)
        self.player.clicked.connect(self.panel.receipt)
        self.session = Session(
            Pipeline(TableReader(), self.engine), self.panel, player=self.player, **args
        )
        self.addCleanup(self.session.close)
        self.session.review()
        self.session.recording = True

    def sample(self, idx):
        self.now += 0.25
        self.live = self.images[idx] if isinstance(idx, int) else idx
        self.session.sample()
        for _ in range(150):
            if not self.session.pending:
                break
            QTest.qWait(2)
        self.assertFalse(self.session.pending)
        self.assertFalse(self.session.clip.frames)

    def commit(self):
        self.assertTrue(self.player.busy)
        # Wait for both Qt timers, including the restore callback under CPU load.
        for _ in range(100):
            if not self.player.busy:
                break
            QTest.qWait(5)
        self.assertFalse(self.player.busy)

    def test_progress_without_stale_clicks(self):
        self.sample(0)
        self.sample(0)
        self.assertFalse(self.player.busy or self.pad.events)
        self.session.toggle_automatic()
        for i, (_, label, x, y) in enumerate(CASES):
            self.sample(i)
            self.assertFalse(self.player.busy)
            self.sample(i)
            self.assertEqual(self.panel.title.text(), label)
            self.commit()
            self.assertEqual(len(self.pad.events), 2 * (i + 1))
            for event, expected in zip(self.pad.events[-2:], ("down", "up")):
                self.assertEqual(event[0], expected)
                self.assertAlmostEqual(event[1], x, delta=3)
                self.assertAlmostEqual(event[2], y, delta=3)
            self.sample(i)
            self.sample(i)
            self.assertFalse(self.player.busy)
        # Dimmed buttons can briefly reappear while the client starts matching.
        self.sample(4)
        self.sample(4)
        self.assertFalse(self.player.busy)
        self.assertEqual(len(self.pad.events), 12)
        self.engine.decide.assert_not_called()

    def test_cancel_on_new_layer_and_f8(self):
        self.session.toggle_automatic()
        for original, replacement in ((0, 1), (3, 4), (4, 5), (5, 4), (0, 2)):
            self.sample(original)
            self.sample(original)
            self.live = self.images[replacement]
            self.commit()
            self.assertFalse(self.pad.events)
        self.sample(5)
        self.sample(5)
        self.assertTrue(self.player.busy)
        self.session.toggle_automatic()
        QTest.qWait(130)
        self.assertFalse(self.pad.events or self.player.busy)
        self.engine.decide.assert_not_called()

    def test_skip_optional_reward_and_ignore_small_animations(self):
        self.session.toggle_automatic()
        self.sample(1)
        self.sample(1)
        self.commit()
        changed = self.images[1].copy()
        changed[386:549, 1520:1708] = 145
        self.sample(changed)
        self.sample(changed)
        self.assertFalse(self.player.busy)
        self.sample(3)
        self.sample(3)
        self.commit()
        self.assertEqual(len(self.pad.events), 4)
