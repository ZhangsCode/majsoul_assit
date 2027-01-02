"""One line of current advice. Only its layout moves, never a previous action."""

import re
from dataclasses import dataclass
from functools import lru_cache

from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QFont, QFontMetrics, QLinearGradient, QPen

from .text import caption, dora_label, explanation, subtext, winds

MOTION_MS = 190
HEIGHT = 25
GAP = 20
PAD = 13


def _engine(item):
    name = item.get("strategy", "")
    if not name:
        return ""
    name = {"Mortal 本地": "Mortal", "Kobalab 牌效": "Kobalab"}.get(name, name)
    note = item.get("strategyNote", "")
    if not note or note == "等待操作":
        return name
    if re.fullmatch(r"第\d+步[自下对上]家两种切法同选", note):
        note = "两种切法一致"
    elif match := re.fullmatch(r"\d+张切法待核，(\d+)种组合均同选", note):
        note = f"{match[1]}组切法一致"
    elif match := re.fullmatch(r"\d+张切法待核 · 抽样(\d+)组同选", note):
        note = f"抽样{match[1]}组一致"
    elif match := re.fullmatch(r"(抽样)?(\d+)种切法分歧 · .+", note):
        note = f"{match[1] or ''}{match[2]}组分歧，按评分选"
    return name + " · " + note


def _reason(item):
    if item.get("previous"):
        text = "刚才 " + item["previous"]
    elif item["action"] == "等待" and item.get("shanten") != 0 and not item.get("yakuHint"):
        return ""
    else:
        text = explanation(item)
    for redundant in ("模型选择不鸣牌", "模型选择鸣牌", "模型选择立直", "已满足和牌条件"):
        text = text.replace(redundant, "")
    return text.replace("模型选择", "").rstrip(" ，·")


def _mode(item):
    status = item.get("autoNote", "")
    if status.startswith("自动"):
        for note in (
            "等待鼠标松开",
            "等待手牌稳定",
            "等待弹窗关闭",
            "等待 Mortal",
            "等待新对局",
            "请手动确认",
        ):
            if note in status:
                return f"自动 · {note}   F8 关闭"
        return "自动   F8 关闭"
    return "仅提示" if status else ""


@lru_cache(maxsize=8)
def _font(size, bold):
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(size)
    font.setBold(bold)
    return font


@dataclass(frozen=True)
class Label:
    text: str
    ink: str
    size: int = 14
    bold: bool = False

    def width(self):
        return QFontMetrics(_font(self.size, self.bold)).horizontalAdvance(self.text) + 2


def labels(item, details):
    """Keep semantic positions stable while letting absent groups collapse to zero."""
    action = item["action"]
    quiet = action in ("等待", "状态")
    accent = "#B8D9EB" if quiet else "#76F0CB" if action == "打" else "#FFCF71"
    title = caption(item).replace("  →  ", " → ")
    if action == "状态":
        title = {"没看清谁刚出了牌": "来牌待确认", "等待清晰牌桌": "识别中"}.get(title, title)
    stats = subtext(item).replace("  ·  ", " · ") if details else ""
    stats = re.sub(r"(\d+) (向听|种|张)", r"\1\2", stats).replace("种 ", "种")
    if quiet and item.get("meldCount"):
        stats = " · ".join(filter(None, (stats, f"{item['meldCount']}组副露")))
    notice = item.get("strategy") == "日麻规则" and item.get("strategyNote")
    show_winds = action != "状态" or item.get("round") or item.get("seat")
    return (
        Label(title, accent, 15 if quiet else 16, True),
        Label(_reason(item) if details else "", "#F7F8F5"),
        Label(stats, "#E2F4F1"),
        Label(dora_label(item).replace("  ·  持有 ", "  持有"), "#FFDB8C"),
        Label(winds(item).replace("  ·  ", "  ") if show_winds else "", "#C3D4DF"),
        Label(_engine(item), "#FFB590" if notice else "#9DE5D5"),
        Label(
            _mode(item),
            "#FFDA89" if item.get("autoNote", "").startswith("自动") else "#C3D4DF",
            13,
            True,
        ),
    )


def layout(item, details, available):
    """Measure the entire line before fitting it. No per-field clipping."""
    parts = labels(item, details)
    widths = [label.width() + GAP if label.text else 0 for label in parts]
    # Squeeze the whole line only if its natural width exceeds the client.
    fit = min(1.0, available / (sum(widths) + PAD + 4))
    return parts, tuple(width * fit for width in widths), fit


def blend(start, end, t):
    if t >= 1:
        return end
    return tuple(x + (y - x) * t for x, y in zip(start, end))


def draw(p, available, line, current):
    parts, target, fit = line
    # New recommendations and F8 state are always fully visible on the first
    # frame. The rest of the line glides into the space between these anchors.
    width = max(sum(current), target[0] + target[-1]) / fit + PAD + 4
    p.save()
    p.translate((available - width * fit) / 2, 1)
    p.scale(fit, 1)
    bg = QLinearGradient(0, 0, 0, HEIGHT)
    bg.setColorAt(0, QColor(19, 40, 47, 247))
    bg.setColorAt(1, QColor(9, 24, 33, 247))
    p.setPen(QPen(QColor(151, 209, 203, 100), 1))
    p.setBrush(bg)
    p.drawRoundedRect(QRectF(0, 0, width, HEIGHT), 12.5, 12.5)
    title = parts[0]
    cap = target[0] / fit
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(title.ink))
    p.drawRoundedRect(QRectF(3, 2, cap, HEIGHT - 4), 10.5, 10.5)
    p.setFont(_font(title.size, title.bold))
    p.setPen(QColor("#092830"))
    p.drawText(QRectF(3, 0, cap, HEIGHT), Qt.AlignCenter, title.text)
    right = width - PAD
    for index in range(len(parts) - 1, 0, -1):
        part = parts[index]
        span = target[index] / fit
        left = right - span + GAP
        if part.text and left > cap + 5:
            # Fade in each complete phrase only when it clears the action.
            # Pack from the right so no intermediate layout overlaps or clips.
            p.setOpacity(min(1.0, (left - cap - 5) / (GAP - 1)))
            p.setFont(_font(part.size, part.bold))
            p.setPen(QColor(part.ink))
            p.drawText(
                QRectF(left, 0, span - GAP, HEIGHT), Qt.AlignVCenter | Qt.AlignLeft, part.text
            )
            if index == len(parts) - 1:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(part.ink))
                p.drawEllipse(QPointF(left - 8, HEIGHT / 2), 2.5, 2.5)
            elif index in (3, 5) and left > cap + GAP + 6:
                p.setPen(QColor("#637F89"))
                p.drawLine(QPointF(left - GAP / 2, 8), QPointF(left - GAP / 2, 17))
        right -= max(current[index] / fit, span)
    p.restore()
