"""The live desktop panel. This module only presents immutable frame results."""

import time
from pathlib import Path

from core import APP_NAME
from core.contracts import Analysis, Window
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .markers import Markers
from .text import caption, dora_label, explanation, subtext, view_data, winds

STYLE = """
QWidget { background:#f5f7f5; color:#153a34; font:14px 'Microsoft YaHei UI' }
QLabel {background:transparent}
QLabel#brand { font:bold 23px 'Microsoft YaHei UI' }
QLabel#small { font-size:13px; color:#54716b }
QLabel#heading { font-weight:bold; font-size:14px; color:#183e37 }
QLabel#rate {background:#e1efe9; color:#176555; padding:5px 10px; border-radius:10px; font-size:12px}
QFrame#state {background:#104f48; border-radius:14px}
QFrame#state QLabel {color:#d8f2e7; font-size:13px}
QFrame#state QLabel#title {font-size:20px; font-weight:bold; color:white}
QFrame#state QLabel#engine {color:#9aebcf; font-size:13px}
QFrame#last {background:#ffffff; border:1px solid #dbe6e1; border-radius:12px}
QFrame#input {background:#fffaf1; border:1px solid #e6d8b9; border-radius:12px}
QFrame#input[active="true"] {background:#ffefcc; border-color:#d19c3b}
QFrame#input QLabel {color:#865318; font-size:13px}
QFrame#input QCheckBox {background:transparent; color:#754311; font-weight:bold}
QFrame#input QLabel#key {background:#f4e4c4; padding:3px 8px; border-radius:5px; font-weight:bold}
QLabel#lastTitle {font-size:15px; font-weight:bold}
QCheckBox {spacing:7px; padding:3px 0}
QPushButton {background:#ffffff; border:1px solid #cedbd6; border-radius:9px; padding:10px 16px}
QPushButton:hover {background:#ebf3ef}
QPushButton#main {background:#106354; color:white; border:1px solid #106354; font-weight:bold}
QPushButton#main:hover {background:#167561}
QPushButton:focus, QCheckBox:focus {outline:1px solid #61bca7}
"""


def label(text, role="small", wrap=False):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(wrap)
    return widget


class Panel(QWidget):
    pauseChanged = pyqtSignal(bool)
    autoChanged = pyqtSignal(bool)
    closing = pyqtSignal()

    def __init__(self, engine_label: str):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} · 雀魂提示")
        icon = QIcon(str(Path(__file__).with_name("icon.svg")))
        self.setWindowIcon(icon)
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(440)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 22)
        layout.setSpacing(12)
        header = QHBoxLayout()
        logo = label("")
        logo.setPixmap(icon.pixmap(36, 36))
        header.addWidget(logo)
        header.addWidget(label(APP_NAME, "brand"))
        header.addStretch()
        self.rate = label("雀魂实战  ·  仅提示", "rate")
        header.addWidget(self.rate)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("state")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 15, 18, 16)
        box.setSpacing(6)
        self.title = label("等待雀魂回到前台", "title", True)
        self.note = label("切回 Steam 版雀魂的四人牌桌即可。", wrap=True)
        box.addWidget(label("决策引擎  /  " + engine_label, "engine"))
        box.addWidget(self.title)
        box.addWidget(self.note)
        layout.addWidget(card)

        self.controls = QFrame()
        self.controls.setObjectName("input")
        auto_layout = QVBoxLayout(self.controls)
        auto_layout.setContentsMargins(15, 9, 15, 11)
        auto_layout.setSpacing(4)
        mode = QHBoxLayout()
        self.auto = QCheckBox("自动打牌")
        self.auto.setToolTip("按 F8 开关自动打牌。切出时不点击，回到雀魂后自动继续。")
        self.auto.toggled.connect(self.autoChanged.emit)
        mode.addWidget(self.auto)
        mode.addStretch()
        mode.addWidget(label("F8  开关", "key"))
        self.mode_note = label("F8 开启或关闭。切出暂停点击，切回后自动继续。", wrap=True)
        auto_layout.addLayout(mode)
        auto_layout.addWidget(self.mode_note)
        layout.addWidget(self.controls)
        self.active = False
        self.indicator = ""
        self.stopped_at = 0
        self.last_action = ""
        self.last_action_at = 0
        self.chained = False

        options = QVBoxLayout()
        options.setSpacing(4)
        options.addWidget(label("牌桌提示", "heading"))
        self.info = QCheckBox("显示推荐理由和进张")
        self.safe = QCheckBox("对手立直时标出现物")
        self.idle = QCheckBox("等待摸牌时显示状态栏")
        for control in (self.info, self.safe, self.idle):
            control.setChecked(True)
            options.addWidget(control)
        layout.addLayout(options)

        recent = QFrame()
        recent.setObjectName("last")
        last = QVBoxLayout(recent)
        last.setContentsMargins(15, 12, 15, 13)
        last.setSpacing(5)
        self.when = label("上次提示")
        self.recent = label("暂时没有操作建议", "lastTitle", True)
        self.why = label("识别到操作时，这里会保留最近一次建议。", wrap=True)
        last.addWidget(self.when)
        last.addWidget(self.recent)
        last.addWidget(self.why)
        layout.addWidget(recent)

        legend = QHBoxLayout()
        for text, color in (
            ("绿色  舍牌", "#15705c"),
            ("金色  操作或切宝", "#98601b"),
            ("蓝色  现物", "#306895"),
        ):
            tag = label(text)
            tag.setStyleSheet("color:" + color)
            legend.addWidget(tag, 1, Qt.AlignCenter)
        layout.addLayout(legend)
        layout.addStretch()
        bottom = QHBoxLayout()
        self.toggle = QPushButton("暂停提示")
        self.toggle.setObjectName("main")
        self.toggle.setCheckable(True)
        self.toggle.toggled.connect(self._pause)
        end = QPushButton("退出")
        end.clicked.connect(self.close)
        bottom.addWidget(self.toggle, 2)
        bottom.addWidget(end, 1)
        layout.addLayout(bottom)
        self.markers = Markers()
        self.adjustSize()

    def _pause(self, paused):
        self.toggle.setText("继续提示" if paused else "暂停提示")
        self.pauseChanged.emit(paused)

    def automatic(self, active: bool, note: str):
        """The coordinator acknowledges the mode, including a failed hotkey."""
        if self.active and not active:
            self.stopped_at = time.monotonic()
            self.last_action = ""
        self.active = active
        self.indicator = ("自动 · " + note + "   F8 关闭") if active else "仅提示 · " + note
        self.mode_note.setText(note)
        if self.auto.isChecked() != active:
            self.auto.blockSignals(True)
            self.auto.setChecked(active)
            self.auto.blockSignals(False)
        self.rate.setText("雀魂实战  ·  自动打牌" if active else "雀魂实战  ·  仅提示")
        if self.controls.property("active") != active:
            self.controls.setProperty("active", active)
            self.controls.style().unpolish(self.controls)
            self.controls.style().polish(self.controls)
        if self.markers.item:
            self.markers.item["autoNote"] = self.indicator
            self.markers.update()

    def receipt(self, label: str, result: Analysis):
        """Keep the strategic reason legible once the button or hand is gone."""
        item = view_data(result)
        if not item.get("ok") or label == "组合":
            return
        now = time.monotonic()
        if label == "舍牌" and self.last_action and now - self.last_action_at < 5 and self.chained:
            self.chained = False
        else:
            self.chained = (label == "过" and item["action"] == "打") or label in (
                "吃",
                "碰",
                "立直",
            )
            why = explanation(item)
            self.last_action = "  ·  ".join(filter(None, (caption(item), why)))
        self.last_action_at = now

    def clear(self):
        self.markers.clear()

    def status(self, title: str, note: str):
        self.clear()
        self.title.setText(title)
        self.note.setText(note)

    def present(self, rect: Window, result: Analysis):
        item = view_data(result)
        visible = self.active or time.monotonic() - self.stopped_at < 3
        if visible:
            item["autoNote"] = self.indicator
        if (
            self.active
            and self.info.isChecked()
            and self.last_action
            and item.get("action") == "等待"
            and time.monotonic() - self.last_action_at < 4
        ):
            item["previous"] = self.last_action
        if not item["ok"]:
            message = item["message"]
            self.title.setText(message)
            self.note.setText("本帧没有可用的操作建议。")
            obs = result.observation
            needs_input = obs.modal or bool(obs.board and obs.board.actions)
            if (
                visible
                or needs_input
                or self.idle.isChecked()
                and (item.get("round") or item.get("seat"))
            ):
                status = dict(item, ok=True, action="状态", indices=[], marks={}, boxes=[])
                self.markers.present(rect, status, False, False)
            else:
                self.clear()
            return

        self.title.setText(caption(item))
        self.note.setText("   ".join(filter(None, [subtext(item), dora_label(item), winds(item)])))
        if item["action"] == "等待":
            if not visible and not self.idle.isChecked():
                self.clear()
                return
        else:
            self.when.setText("上次提示    " + time.strftime("%H:%M:%S") + "    " + winds(item))
            self.recent.setText(caption(item))
            notes = [explanation(item), dora_label(item), item.get("issue")]
            self.why.setText("  ·  ".join(filter(None, notes)) or "已标出推荐操作。")
        self.markers.present(rect, item, self.info.isChecked(), self.safe.isChecked())

    def closeEvent(self, event):
        self.closing.emit()
        self.clear()
        self.markers.close()
        event.accept()
