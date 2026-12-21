"""Click-through rendering only. All coordinates are client pixels."""

from statistics import median

from core import APP_NAME
from PyQt5.QtCore import QEasingCurve, QPointF, QRectF, Qt, QVariantAnimation
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPolygonF
from PyQt5.QtWidgets import QWidget

from . import strip

MINT = "#6CFFD3"
GOLD = "#FFCF5D"
INK = "#092d2a"


def _scale(w, h):
    return max(0.68, min(1.8, min(w / 1750, h / 960)))


def paint(p, sz, item, details=True, safety=True, *, line=None, current=None):
    if not item or not item.get("ok"):
        return
    w, h = sz
    factor = _scale(w, h)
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
            QPolygonF(
                [QPointF(x, y), QPointF(x - a, y - a * 1.32), QPointF(x + a, y - a * 1.32)]
            )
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
    line = line or strip.layout(item, details, w / factor - 12)
    strip.draw(p, w / factor, line, current or line[1])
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
        self.line = self.current = None
        self.motion = QVariantAnimation(self)
        self.motion.setDuration(strip.MOTION_MS)
        self.motion.setEasingCurve(QEasingCurve.InOutSine)
        self.motion.setStartValue(0.0)
        self.motion.setEndValue(1.0)
        self.motion.valueChanged.connect(self._move_strip)

    def _move_strip(self, fraction):
        if self.line is not None:
            self.current = strip.blend(self.start_widths, self.line[1], fraction)
            self._update_strip()

    def _update_strip(self):
        self.update(0, 0, self.width(), int(28 * _scale(self.width(), self.height())) + 2)

    def _layout(self, animate):
        w, h = self.width(), self.height()
        line = strip.layout(self.item, self.details, w / _scale(w, h) - 12)
        previous = self.line
        self.line = line
        if not animate or self.current is None:
            self.motion.stop()
            self.current = line[1]
        elif not previous or previous[1] != line[1]:
            self.motion.stop()
            self.start_widths = self.current
            self.motion.start()

    def mode(self, indicator):
        if self.item:
            if self.item.get("autoNote") == indicator:
                return
            self.item["autoNote"] = indicator
            self._layout(True)
            self._update_strip()

    def present(self, rect, item, details, safety):
        self.item = item
        self.details = details
        self.safety = safety
        same = self.isVisible() and self.geometry().getRect() == tuple(rect[1:])
        if not same:
            self.setGeometry(*rect[1:])
        self._layout(same)
        if not same:
            self.show()
        self.update()

    def clear(self):
        self.motion.stop()
        self.item = self.line = self.current = None
        if self.isVisible():
            self.hide()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(event.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)
        paint(
            p,
            (self.width(), self.height()),
            self.item,
            self.details,
            self.safety,
            line=self.line,
            current=self.current,
        )
        p.end()
