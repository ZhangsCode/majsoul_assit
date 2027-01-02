"""Negative controls for grid recovery, call history and animated tiles."""

import unittest
from pathlib import Path

import cv2
import numpy as np
from core.contracts import Board, Issue, unpack
from recognition.choices import bright_face
from recognition.grid import hand_grid, red_glint, reflected_face, river_grid, side_cells
from recognition.settlement import read_layer
from recognition.table import _boxes, _dora, _rivers
from recognition.tiles import _match, _orient, _check_bamboo
from recognition.tracking import Timeline, _rim_score, glow_evidence
from test_recognition import FACES, board, tile


class TestGrid(unittest.TestCase):
    def test_third_row_continues_only_after_eighteen_contiguous_discards(self):
        blank = np.zeros((1000, 1920, 3), np.uint8)

        def position(seat, row, col):
            if seat in (0, 2):
                pitch = 57.5 + 1.6 * row if seat == 0 else 50 - 0.95 * row
                cx = 960 + ((col - 2.5) * pitch - 6 if seat == 0 else (2.5 - col) * pitch)
                y = 503 + 59 * row if seat == 0 else round(225 - 40.5 * row)
                return round(cx - pitch * 0.47), y, round(pitch * 0.94), 58 if seat == 0 else 37
            j = col if seat == 3 else 5 - col
            y = round(269 + 33 * j / (1 - 0.014 * j))
            offset = (1 + 0.48 * (y / 1000 - 0.28)) * (198 + 70 * row)
            cx = 960 + (offset if seat == 1 else -offset)
            return round(cx - 34), y, 68, round(34 + 0.032 * (y - 269))

        for seat in range(4):
            prefix = [position(seat, j, k) for j in range(3) for k in range(6)]
            extra = [position(seat, 2, k) for k in range(6, 10)]
            self.assertCountEqual(river_grid(blank, prefix + extra, 1000, 0), prefix + extra)
            for missing in (0, 10, 17, 18):
                boxes = prefix + extra
                boxes.pop(missing)
                self.assertFalse(set(extra).intersection(river_grid(blank, boxes, 1000, 0)))

    def test_arm_over_pon_does_not_double_count_faces(self):
        pic = np.zeros((1000, 1920, 3), np.uint8)
        pon = [(1467, 39, 64, 34), (1475, 65, 65, 36), (1497, 92, 54, 46)]
        for x, y, w, h in pon:
            pic[y + 1 : y + h - 11, x + 2 : x + w] = 221
        merged = (1481, 41, 181, 155)
        for arm in ((1481, 41, 439, 402), merged):
            result = side_cells(pic, pon + [arm], 1000, 0)
            self.assertEqual([b for b in result if b != arm], pon)
        self.assertEqual(len(side_cells(pic, [merged], 1000, 0)), 3)

    def test_one_row_may_have_two_real_kakan_faces(self):
        pic = np.zeros((1000, 1920, 3), np.uint8)
        pair = [(1450, 91, 48, 34), (1502, 91, 48, 34)]
        for x, y, w, h in pair:
            pic[y : y + h, x : x + w] = 220
        merged = (1449, 90, 103, 47)
        self.assertEqual(side_cells(pic, [merged], 1000, 0), pair)
        self.assertEqual(side_cells(pic, [pair[0], merged], 1000, 0), pair)

    def test_missing_candidate_still_needs_a_face(self):
        pic = board(["2p", "3p", "4p", "5z", "7s", "8s"])
        boxes = [(271 + 88 * i, 896, 85, 128) for i in range(6)]
        for i, value in [(0, "2p"), (2, "4p"), (3, "5z")]:
            gapped = boxes[:i] + boxes[i + 1 :]
            restored = hand_grid(pic, gapped, 1010)
            self.assertEqual(restored, boxes)
            self.assertEqual(_match(_orient(pic, restored[i]))[0], value)
            x, y, w, h = boxes[i]
            for fill in (40, 222):
                hidden = pic.copy()
                hidden[y : y + h, x - 2 : x + w + 2] = fill
                self.assertEqual(hand_grid(hidden, gapped, 1010), gapped)
        self.assertEqual(hand_grid(pic, boxes[:-1], 1010), boxes[:-1])

    def test_placeholder_outside_indicator_strip(self):
        pic = board(["2p", "3p", "4p"])
        warnings = []
        self.assertEqual(
            _dora(pic, [(27, 74, 49, 65), (352, 105, 33, 53)], 1010, 22, warnings), ["5z"]
        )
        self.assertFalse(warnings)
        _dora(pic, [(27, 74, 49, 65), (131, 74, 49, 65)], 1010, 22, warnings)
        self.assertIn(Issue("dora"), warnings)

    def test_diagonal_glint_preserves_red_but_never_unshades_it(self):
        y, x = np.indices((72, 72))
        for path in sorted(FACES.glob("??.png")):
            name = path.stem
            pic = tile(name)[16:125, 3:77].copy()
            pic[:19, 57:] = 222
            pic = cv2.resize(pic, (72, 72))
            for gain in (1, 0.58):
                for offset in (22, 62, 92):
                    stripe = np.clip(1 - abs(x + 0.7 * y - offset) / 15, 0, 1)
                    lit = np.clip(pic * gain + stripe[:, :, None] * 142, 0, 255).astype(np.uint8)
                    with self.subTest(face=name, gain=gain, x=offset):
                        result = red_glint(lit)
                        recovered = reflected_face(lit)
                        if recovered is not None:
                            self.assertEqual(recovered[0], name)
                        if name.startswith("0"):
                            self.assertIsNotNone(result)
                            self.assertEqual(result[0], name)
                            self.assertEqual(bright_face(lit, (0, 0, 72, 72)), gain == 1)
                        else:
                            self.assertIsNone(result)

    def test_modal_requires_both_dark_panel_and_gold_button(self):
        pic = np.zeros((1000, 1920, 3), np.uint8)
        pic[375:625, 600:1320] = (78, 45, 28)
        self.assertFalse(read_layer(pic)[1])
        pic[621:675, 820:1100] = (73, 196, 235)
        self.assertTrue(read_layer(pic)[1])
        pic[375:620, 600:1320] = (0, 0, 0)
        self.assertFalse(read_layer(pic)[1])

    def test_side_bevel_never_removes_four_bamboo_column(self):
        for code in ("2s", "4s"):
            crop = tile(code)[16:125, 3:77].copy()
            crop[:19, 57:] = 222
            face = cv2.resize(crop, (74, 74))
            face[:, :4] = 65
            self.assertEqual(_check_bamboo(face, "4s", 0.42)[0], code)

    def test_weak_dots_do_not_become_two_bamboo_on_color_alone(self):
        for path in FACES.glob("??.png"):
            code = path.stem
            if code == "2s":
                continue
            face = tile(code)[16:125, 3:77].copy()
            face[:19, 57:] = 222
            for width in (10, 12, 14, 16):
                tiny = cv2.resize(face, (width, 2 * width), interpolation=cv2.INTER_AREA)
                blurry = cv2.resize(tiny, (74, 74))
                self.assertNotEqual(_check_bamboo(blurry, "2p", 0.44)[0], "2s", code)
        stripe = np.full((74, 74, 3), 222, np.uint8)
        stripe[:, 28:44] = (89, 141, 42)
        self.assertEqual(_check_bamboo(stripe, "2p", 0.44), ("2p", 0.44))


class TestRim(unittest.TestCase):

    def test_bottom_left_glow_over_merged_seven_pin_and_seven_sou(self):
        path = Path(__file__).resolve().parents[2] / "validation/details/left-tail-7s.png"
        strip = cv2.imdecode(np.frombuffer(path.read_bytes(), np.uint8), 1)
        expected = "65z6m2p2s2p4z203s67p1z339p27s"
        source = dict(seat=3, tile="7s")
        for i, crop in enumerate(np.vsplit(strip, 3)):
            whole = np.full((1009, 1920, 3), (100, 64, 32), np.uint8)
            whole[245:550, 491:812] = crop
            for scale in (1, 5 / 6, 2 / 3, 0.5):
                pic = cv2.resize(whole, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
                warnings = []
                rivers, _, _, boxes = _rivers(pic, _boxes(pic), 1009 * scale, 0, warnings)
                self.assertEqual(len(rivers[3]), 18)
                self.assertEqual(rivers[3][-1], "7s")
                if i < 2 and scale > 0.5:
                    self.assertEqual(rivers[3], unpack(expected))
                    self.assertFalse(warnings)
                data = dict(
                    boxes=[(round(271 * scale), 866, 86, 135)],
                    river_boxes=boxes,
                    rivers=["", "", "", expected],
                )
                self.assertEqual(glow_evidence(pic, data), (source if i < 2 else None, False))
                if i == 0 and scale == 1:
                    for area in (np.s_[505:540, 516:655], np.s_[450:507, 505:549]):
                        removed = pic.copy()
                        removed[area] = (100, 64, 32)
                        self.assertEqual(glow_evidence(removed, data), (None, False))
                    # A split cannot supply a source if the text lost two faces.
                    data["rivers"][3] = "65z6m2p2s2p4z203s6p1z339p2s"
                    self.assertEqual(glow_evidence(pic, data), (None, True))

    def setUp(self):
        self.pic = np.full((600, 1920, 3), (90, 55, 27), np.uint8)
        self.boxes = [(600, 320, 70, 42), (600, 411, 70, 42)]
        self.green = (138, 196, 82)
        self.data = dict(
            boxes=[(278, 866, 86, 135)],
            rivers=["", "", "", "1s4p"],
            river_boxes=[[], [], [], self.boxes],
        )
        for x, y, w, h in self.boxes:
            self.pic[y : y + h, x : x + w] = 224

    def light(self, index):
        x, y, w, h = self.boxes[index]
        cv2.rectangle(self.pic, (x - 4, y - 4), (x + w + 4, y + h + 4), self.green, 3)

    def test_ink_felt_and_one_edge_are_not_a_frame(self):
        box = self.boxes[-1]
        self.pic[420:444, 615:656] = self.green
        self.assertEqual(_rim_score(self.pic, box, 1000), 0)
        self.pic[405:410, 600:670] = self.green
        self.assertEqual(_rim_score(self.pic, box, 1000), 0)
        self.pic[:] = self.green
        self.pic[411:453, 600:670] = 224
        self.assertEqual(_rim_score(self.pic, box, 1000), 0)

    def test_only_one_unambiguous_terminal_is_allowed(self):
        self.light(1)
        self.assertEqual(glow_evidence(self.pic, self.data), (dict(seat=3, tile="4p"), False))
        self.light(0)
        self.assertEqual(glow_evidence(self.pic, self.data), (None, True))
        self.pic[380:] = 40
        self.assertEqual(glow_evidence(self.pic, self.data), (None, True))

    def test_neighbor_ink_is_excluded_before_ranking(self):
        pic = self.pic.copy()
        pic[394:404, 608:662] = self.green
        pic[462:473, 608:662] = self.green
        target = self.boxes[-1]
        neighbors = [(600, 369, 70, 42), target, (600, 453, 70, 42)]
        self.assertGreater(_rim_score(pic, target, 1000), 0)
        self.assertEqual(_rim_score(pic, target, 1000, neighbors), 0)

    def test_drop_cache_on_window_change_conflict_expiry_or_uncertain_last(self):
        b = Board(
            "135589p23467s55z",
            seat="E",
            round="E",
            rivers=("", "", "", "1s4p"),
            dora="4s",
            actions=("吃", "过"),
        )
        data = b.to_wire()
        source = dict(seat=3, tile="4p")
        for delay, change, conflict in (
            (1.46, {}, False),
            (0.4, {"dora": "7s"}, False),
            (0.5, {"actions": ["过"]}, False),
            (0.6, {"warnings": [Issue("river", 3, (1,))]}, False),
            (0.6, {"warnings": [Issue("river", 3).to_wire()]}, False),
            (0.7, {}, True),
        ):
            history = Timeline()
            self.assertEqual(history.update(data, 10, glow=source), source)
            self.assertIsNone(history.update({**data, **change}, 10 + delay, conflict=conflict))
            self.assertIsNone(history.update(data, 10 + delay + 0.1))

    def test_new_discard_contradicting_light_needs_another_frame(self):
        history = Timeline()
        b = Board("135589p23467s55z", rivers=("", "", "", "4p"), actions=("吃", "过"))
        history.update(b.to_wire(), 1)
        data = dict(b.to_wire(), rivers=["", "3m", "", "4p"])
        source = dict(seat=3, tile="4p")
        self.assertIsNone(history.update(data, 1.3, glow=source))
        self.assertIsNone(history.update(data, 1.6))
        self.assertEqual(history.update(data, 1.9, glow=source), source)
