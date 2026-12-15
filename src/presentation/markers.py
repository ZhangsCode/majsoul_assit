"""Click-through rendering only. All coordinates are client pixels."""

from statistics import median

from core import APP_NAME
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import QWidget

from .text import caption, dora_label, explanation, subtext, winds

MINT = "#6CFFD3"
GOLD = "#FFCF5D"
INK = "#092d2a"


def paint(p, sz, item, details=True, safety=True):
    if not item or not item.get("ok"):
        return
    w, h = sz
    factor = max(0.68, min(1.8, min(w / 1750, h / 960)))
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    p.save()
    p.scale(factor, factor)

    def font(size, bold=True):
        f = QFont("Microsoft YaHei UI")
        f.setPixelSize(size)
        f.setBold(bold)
        p.setFont(f)
        return QFontMetrics(f)

    def chip(x, y, words, color, size):
        fm = font(size)
        length = fm.horizontalAdvance(words) + 22
        r = QRectF(x - length / 2, y - 15, length, 30)
        p.setPen(QPen(QColor(INK), 2))
        p.setBrush(QColor(color))
        p.drawRoundedRect(r, 9, 9)
        p.setPen(QColor(INK))
        p.drawText(r, Qt.AlignCenter, words)

    def pointer(x, y, color, big=True):
        a = 11 if big else 8
        p.setPen(QPen(QColor(INK), 2.5, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(QColor(color))
        p.drawPolygon(
            QPolygonF([QPointF(x, y), QPointF(x - a, y - a * 1.32), QPointF(x + a, y - a * 1.32)])
        )

    a = item["action"]
    quiet = a in ("等待", "状态")
    color = "#c3e2f4" if quiet else GOLD if a != "打" else MINT
    # The hand moves under a stationary overlay on mouse-over. Keep the
    # ink outside its entire travel, including before the first repaint.
    ceiling = None
    if a == "打" and not item["marks"] and item["boxes"]:
        ceiling = median(b[1] for b in item["boxes"]) - 0.052 * min(w * 9 / 16, h)

    def tile_y(y):
        return (min(y, ceiling) if ceiling is not None else y) / factor

    for i in item["indices"]:
        x, y, bw, bh = item["boxes"][i]
        x = (x + bw * 0.5) / factor
        y = tile_y(y)
        pointer(x, y - 4, color)
        if a in ("立直", "打") and (details or item.get("doraLoss")):
            chip(
                x,
                y - 37,
                "切宝" if item.get("doraLoss") else "打",
                GOLD if item.get("doraLoss") else color,
                15,
            )
    k = item.get("safeIndex")
    if safety and k is not None and k not in item["indices"] and k < len(item["boxes"]):
        x, y, bw, bh = item["boxes"][k]
        x = (x + bw * 0.5) / factor
        y = tile_y(y)
        pointer(x, y - 4, "#B7DBFF", False)
        chip(x, y - 34, "安", "#B7DBFF", 14)
    actionkey = "杠" if a in ("暗杠", "加杠") else a
    if a == "打" and (
        item.get("declinedKan") or item.get("declinedReach") or item.get("declinedDraw")
    ):
        actionkey = "过"
    if actionkey != "打" and actionkey in item["marks"]:
        x, y, ht = item["marks"][actionkey]
        if len(item["marks"]) > 3:
            # An arrow above a lower button can cover a different action
            # on the upper row. Outline only the selected cell instead.
            s = min(w * 9 / 16, h)
            bounds = QRectF(
                (x - 0.116 * s) / factor,
                (y - 0.054 * s) / factor,
                0.232 * s / factor,
                0.108 * s / factor,
            )
            p.setBrush(Qt.NoBrush)
            for ink, stroke in ((INK, 5), (GOLD, 3)):
                p.setPen(QPen(QColor(ink), stroke))
                p.drawRoundedRect(bounds, 12, 12)
        else:
            pointer(x / factor, (y - ht * 0.65) / factor - 7, GOLD)
    # Keep the strip above the opposite player's melds. Capturing an earlier
    # caption over those tiles would corrupt visible counts on the next tick.
    # On a 960px client the top edge of a meld can start at y=16.
    strip_scale = min(1.0, min(w * 9 / 16, h) * 0.029 / (27 * factor))
    p.scale(1, strip_scale)
    left = caption(item)
    pieces = [(left, color, 15 if quiet else 17, True)]
    if item.get("autoNote"):
        pieces.insert(0, (item["autoNote"], "#FFD379", 14, True))
    if item.get("strategy"):
        pieces.append(
            (
                item["strategy"]
                + (" · " + item["strategyNote"] if item.get("strategyNote") else ""),
                "#a6dfd1",
                13,
                False,
            )
        )
    if details:
        if item.get("previous"):
            pieces.append(("刚才  " + item["previous"], "#fff9eb", 14, False))
        elif explanation(item) and (
            a != "等待" or item.get("shanten") == 0 or item.get("yakuHint")
        ):
            pieces.append((explanation(item), "#fff9eb", 14, False))
        if subtext(item):
            pieces.append((subtext(item), "#e4f3e9", 14, False))
    if quiet and item.get("meldCount"):
        pieces.append((str(item["meldCount"]) + " 组副露", "#c6e0de", 14, False))
    if dora_label(item):
        pieces.append(
            (dora_label(item), "#ffde87" if item.get("doraNames") else "#ffaf91", 14, False)
        )
    if a != "状态" or item.get("round") or item.get("seat"):
        pieces.append((winds(item), "#a6dfd1", 14, False))
    widths = [font(size, bold).horizontalAdvance(words) + 3 for words, _, size, bold in pieces]
    width = sum(widths) + 18 * (len(pieces) - 1) + 28
    if width > w / factor - 12:
        p.scale((w / factor - 12) / width, 1)
        w = factor * (width + 12)
    height = 25
    x = (w / factor - width) * 0.5
    y = 1
    p.setPen(QPen(QColor("#87589989"), 1))
    p.setBrush(QColor(6, 31, 34, 235))
    p.drawRoundedRect(QRectF(x, y, width, height), 8, 8)
    x += 14
    for i, ((words, c, size, bold), span) in enumerate(zip(pieces, widths)):
        if i:
            p.setPen(QColor("#55746f"))
            p.drawLine(QPointF(x - 10, y + 7), QPointF(x - 10, y + height - 7))
        p.setPen(QColor(c))
        font(size, bold)
        p.drawText(QRectF(x, y, span, height), Qt.AlignVCenter | Qt.AlignLeft, words)
        x += span + 18
    p.restore()


class Markers(QWidget):
    def __init__(self):
        flags = (
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool
            | Qt.WindowTransparentForInput
            | Qt.WindowDoesNotAcceptFocus
            | Qt.NoDropShadowWindowHint
        )
        super().__init__(None, flags)
        self.setWindowTitle(f"{APP_NAME} · 牌面标记")
        for attr in (
            Qt.WA_TranslucentBackground,
            Qt.WA_TransparentForMouseEvents,
            Qt.WA_ShowWithoutActivating,
        ):
            self.setAttribute(attr, True)
        self.item = None

    def present(self, rect, item, details, safety):
        self.item = item
        self.details = details
        self.safety = safety
        if not self.isVisible() or self.geometry().getRect() != tuple(rect[1:]):
            self.setGeometry(*rect[1:])
            self.show()
        self.update()

    def clear(self):
        self.item = None
        if self.isVisible():
            self.hide()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        paint(p, (self.width(), self.height()), self.item, self.details, self.safety)
        p.end()
