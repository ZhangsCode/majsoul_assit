"""The live desktop panel. This module only presents immutable frame results."""

import time
from pathlib import Path

from core import APP_NAME
from core.contracts import SEATS, Analysis, Window
from recognition.settlement import OFFLINE, RESUME, RETURN_TO_TABLE
from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QIcon
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .markers import Markers
from .text import (
    caption,
    dora_label,
    explanation,
    journal_text,
    round_text,
    scores_text,
    subtext,
    tile_name,
    view_data,
    winds,
)

STYLE = """
QWidget { background:#f5f7f5; color:#153a34; font:14px 'Microsoft YaHei UI' }
QLabel {background:transparent}
QLabel#brand { font:bold 22px 'Microsoft YaHei UI' }
QLabel#small { font-size:13px; color:#54716b }
QLabel#heading { font-weight:bold; font-size:14px; color:#183e37 }
QLabel#rate {background:#e1efe9; color:#176555; padding:5px 10px; border-radius:10px; font-size:12px}
QFrame#state {background:#104f48; border-radius:14px}
QFrame#state QLabel {color:#d8f2e7; font-size:13px}
QFrame#state QLabel#title {font-size:20px; font-weight:bold; color:white}
QFrame#state QLabel#engine {color:#9aebcf; font-size:13px}
QLabel#history {color:#24685d; font-size:12px}
QComboBox {background:white; border:1px solid #bacec7; border-radius:7px; padding:6px 12px; font-weight:bold; color:#105b50}
QComboBox:focus, QComboBox:hover {border-color:#278573}
QComboBox::drop-down {border:0; width:28px}
QComboBox::down-arrow {image:url("CHEVRON"); width:14px; height:10px}
QComboBox:disabled {background:#e9efeb; color:#55726d}
QComboBox QAbstractItemView {background:white; selection-background-color:#d7eee6; selection-color:#103e37; padding:4px; outline:0}
QFrame#last {background:#ffffff; border:1px solid #dbe6e1; border-radius:12px}
QFrame#input {background:#fffaf1; border:1px solid #e6d8b9; border-radius:12px}
QFrame#input[active="true"] {background:#ffefcc; border-color:#d19c3b}
QFrame#input QLabel {color:#865318; font-size:13px}
QFrame#input QCheckBox {background:transparent; color:#754311; font-weight:bold}
QFrame#input QCheckBox::indicator:unchecked {width:13px; height:13px; border:1px solid #be995c; background:white; border-radius:3px}
QFrame#input QLabel#key {background:#f4e4c4; padding:3px 8px; border-radius:5px; font-weight:bold}
QLabel#lastTitle {font-size:15px; font-weight:bold}
QCheckBox {spacing:7px; padding:3px 0}
QPushButton {background:#ffffff; border:1px solid #cedbd6; border-radius:9px; padding:10px 16px}
QPushButton:hover {background:#ebf3ef}
QPushButton#main {background:#106354; color:white; border:1px solid #106354; font-weight:bold}
QPushButton#main:hover {background:#167561}
QPushButton:focus, QCheckBox:focus {outline:1px solid #61bca7}
"""


class WrappedLabel(QLabel):
    """Keep a complete second line visible as the data changes on a fixed-size desktop."""

    def fit(self):
        if self.width() > 100:
            self.setMinimumHeight(self.heightForWidth(self.width()))

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit()


def label(text, role="small", wrap=False):
    widget = WrappedLabel(text) if wrap else QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(role)
    widget.setWordWrap(wrap)
    return widget


class Panel(QWidget):
    pauseChanged = pyqtSignal(bool)
    autoChanged = pyqtSignal(bool)
    engineRequested = pyqtSignal(str)
    closing = pyqtSignal()

    def __init__(self, engine_label: str, *, engines=None, selected=None):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} · 雀魂提示")
        icon = QIcon(str(Path(__file__).with_name("icon.svg")))
        self.setWindowIcon(icon)
        self.setStyleSheet(
            STYLE.replace("CHEVRON", Path(__file__).with_name("chevron.svg").as_posix())
        )
        self.setMinimumWidth(494)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 17, 20, 18)
        layout.setSpacing(9)
        header = QHBoxLayout()
        logo = label("")
        logo.setPixmap(icon.pixmap(36, 36))
        header.addWidget(logo)
        header.addWidget(label(APP_NAME, "brand"))
        header.addStretch()
        self.rate = label("雀魂实战  ·  仅提示", "rate")
        header.addWidget(self.rate)
        layout.addLayout(header)

        engine_row = QHBoxLayout()
        engine_row.addWidget(label("决策引擎", "heading"))
        self.engine = QComboBox()
        self.engine.setObjectName("decisionEngine")
        self.engine.setAccessibleName("决策引擎")
        self.engine.setToolTip("记住本地引擎选择。云端需单独确认。F8 状态保持不变。")
        self.labels = engines or {"rules": engine_label}
        for key, name in self.labels.items():
            self.engine.addItem(name, key)
        self.current_key = selected or next(iter(self.labels))
        self.engine.setCurrentIndex(self.engine.findData(self.current_key))
        self.engine.activated[int].connect(self._switch)
        engine_row.addWidget(self.engine, 1)
        layout.addLayout(engine_row)

        card = QFrame()
        card.setObjectName("state")
        box = QVBoxLayout(card)
        box.setContentsMargins(18, 15, 18, 16)
        box.setSpacing(6)
        self.title = label("等待雀魂回到前台", "title", True)
        self.note = label("切回 Steam 版雀魂的四人牌桌即可。", wrap=True)
        self.origin = label("当前引擎  ·  " + engine_label, "engine", True)
        box.addWidget(self.origin)
        box.addWidget(self.title)
        box.addWidget(self.note)
        layout.addWidget(card)

        board = QFrame()
        board.setObjectName("last")
        readings = QVBoxLayout(board)
        readings.setContentsMargins(15, 9, 15, 10)
        readings.setSpacing(5)
        row = QHBoxLayout()
        self.score_header = label("等待计分盘", "heading")
        self.history = label("本局记录", "history")
        row.addWidget(self.score_header)
        row.addStretch()
        row.addWidget(self.history)
        readings.addLayout(row)
        self.scores = label("自家 —     下家 —     对家 —     上家 —")
        readings.addWidget(self.scores)
        self.forecast = label("", "history", True)
        self.forecast.hide()
        readings.addWidget(self.forecast)
        layout.addWidget(board)

        self.controls = QFrame()
        self.controls.setObjectName("input")
        auto_layout = QVBoxLayout(self.controls)
        auto_layout.setContentsMargins(15, 9, 15, 11)
        auto_layout.setSpacing(4)
        mode = QHBoxLayout()
        self.auto = QCheckBox("自动打牌")
        self.auto.setToolTip("F8 开启自动打牌、结算和再来一场。切出约 3 秒后自动切回雀魂。")
        self.auto.toggled.connect(self.autoChanged.emit)
        mode.addWidget(self.auto)
        mode.addStretch()
        mode.addWidget(label("F8  开关", "key"))
        self.mode_note = label("F8 开启后自动切回雀魂、打牌、结算并再来一场。", wrap=True)
        auto_layout.addLayout(mode)
        auto_layout.addWidget(self.mode_note)
        layout.addWidget(self.controls)
        self.active = False
        self.indicator = ""
        self.stopped_at = 0
        self.last_action = ""
        self.last_action_at = 0
        self.chained = False
        self.paused = False
        self.loading_key = None
        self.last_board = None

        options = QVBoxLayout()
        options.setSpacing(1)
        options.addWidget(label("牌桌提示", "heading"))
        self.info = QCheckBox("显示推荐理由和进张")
        self.safe = QCheckBox("对手立直时标出现物")
        self.idle = QCheckBox("等待摸牌时显示状态栏")
        self.clip = QCheckBox("短录像去反光")
        self.clip.setToolTip(
            "用最近 1 秒画面复核反光、手切与摸切。切出或暂停时清空缓存。Debug 可另存异常帧。"
        )
        for control in (self.info, self.safe, self.idle, self.clip):
            control.setChecked(True)
            options.addWidget(control)
        layout.addLayout(options)
        diagnostics = QHBoxLayout()
        self.debug = QCheckBox("Debug 本地记录")
        self.debug.setToolTip(
            "牌局和异常图约 256 MiB。F8 自动时另存卡顿前后回放，约 192 MiB 循环覆盖。"
            "双击 local/debug/incidents 内的 HTML 可逐帧复查。"
            "仅遮挡常见昵称区域，画面仍可能包含个人信息。请勿直接分享。"
        )
        self.debug_note = label("关闭时不写入调试样本", "history")
        self.debug_note.setToolTip(
            "当前引擎实际决策次数 / 选用它时的独立自动提交总数。"
            "组合和后续出牌不重复计数。待读为本次记录中各引擎的去重异常帧数。"
        )
        diagnostics.addWidget(self.debug)
        diagnostics.addStretch()
        diagnostics.addWidget(self.debug_note)
        layout.addLayout(diagnostics)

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
        self.replays = QPushButton("回放目录")
        self.replays.setToolTip("打开本机卡顿回放目录。自动打牌会抢回焦点，查看前可按 F8 切回手动。")
        end = QPushButton("退出")
        end.clicked.connect(self.close)
        bottom.addWidget(self.toggle, 2)
        bottom.addWidget(self.replays, 1)
        bottom.addWidget(end, 1)
        layout.addLayout(bottom)
        self.markers = Markers()
        self.adjustSize()

    def confirm_cloud(self):
        return (
            QMessageBox.question(
                self,
                "启用第三方云端决策",
                "本次使用 Akagi 云端时，助手会把本局 MJAI 事件发送至 mjapi.shinkuan.me，"
                "包括自己的手牌、摸牌、公开牌、点数和局况。不会上传截图、昵称或账号。\n\n"
                "服务方可能按请求收费。立直、吃碰可能需要两次请求。切回本地引擎或退出即可停止。"
                "本次要启用吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            == QMessageBox.Yes
        )

    def _switch(self, index):
        key = self.engine.itemData(index)
        if key != self.current_key and key in self.labels:
            self.loading(key)
            self.engineRequested.emit(key)

    def loading(self, key):
        self.loading_key = key
        self.engine.setEnabled(False)
        self.engine.setCurrentIndex(self.engine.findData(key))
        self.origin.setText("正在加载  ·  " + self.labels[key])
        self.title.setText("正在切换引擎")
        self.note.setText("准备完成后会从新画面重新判断，期间不会点击。")
        self.forecast.hide()
        self.last_action = ""
        self.chained = False
        self.clear()

    def switched(self, key, error=""):
        self.loading_key = None
        if not error:
            self.current_key = key
            self.when.setText("上次提示")
            self.recent.setText("等待新引擎的第一条建议")
            self.why.setText("切回雀魂四人牌桌后继续。")
        self.engine.setCurrentIndex(self.engine.findData(self.current_key))
        self.engine.setEnabled(True)
        name = self.labels[self.current_key]
        self.origin.setText("当前引擎  ·  " + name)
        if error:
            self.title.setText("切换失败，继续使用" + name)
            self.note.setText(error)
            self.engine.setToolTip(error)
        else:
            self.engine.setToolTip("记住本地引擎选择。云端需单独确认。F8 状态保持不变。")
            self.status(
                "已暂停" if self.paused else "等待雀魂回到前台",
                "点击继续提示后重新识别。" if self.paused else "切回四人牌桌后读取新画面。",
            )

    def _stale(self):
        if self.forecast.text().startswith("可能待牌"):
            full = self.forecast.toolTip()
            self.forecast.setText(self.forecast.text().replace("可能待牌", "上次预测", 1))
            self.forecast.setToolTip(full)
        if self.last_board:
            self.score_header.setText("上次  " + round_text(self.last_board))
        if not self.loading_key:
            self.origin.setText("当前引擎  ·  " + self.labels[self.current_key])

    def _scoreboard(self, result, item):
        b = result.observation.board
        if b is None:
            self._stale()
            return
        self.last_board = b
        self.score_header.setText(round_text(b))
        self.scores.setText(scores_text(b))
        if b.history:
            total = sum(e.kind == "discard" for e in b.history.events)
            self.history.setText(("逐巡" if b.history.ordered else "分家") + f"记录 {total} 张")
            self.history.setToolTip(journal_text(b))
        else:
            self.history.setText("记录暂停")
            self.history.setToolTip("")
        r = result.reply
        name = r.get("strategy") or self.labels[self.current_key]
        note = item.get("strategyNote")
        suffix = ("  ·  " + note) if note else ""
        self.origin.setText(
            ("本帧决策  ·  " if r.get("ok") else "当前引擎  ·  ") + name + suffix
        )
        predicted = r.get("predictions", {})
        rows = [
            (SEATS[int(i)], list(map(tile_name, row)))
            for i, row in sorted(predicted.items())
            if row
        ]
        notes = [
            seat + " " + "、".join(row[:2]) + ("…" if len(row) > 2 else "")
            for seat, row in rows
        ]
        self.forecast.setText("可能待牌    " + "    ".join(notes))
        full = [seat + "   " + "、".join(row) for seat, row in rows]
        self.forecast.setToolTip(
            "\n".join(full + ["模型估计，不能据此确定对手已听牌，未列出的牌也可能放铳。"])
        )
        self.forecast.setVisible(bool(notes))

    def _pause(self, paused):
        self.paused = paused
        self.toggle.setText("继续提示" if paused else "暂停提示")
        self.pauseChanged.emit(paused)

    def automatic(self, active: bool, note: str):
        """The coordinator acknowledges the mode, including a failed hotkey."""
        if self.active and not active:
            self.stopped_at = time.monotonic()
            self.last_action = ""
        self.active = active
        self.indicator = ("自动 · F8 关闭  " if active else "仅提示 · ") + note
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
        self.markers.mode(self.indicator)

    def receipt(self, label: str, result: Analysis):
        """Keep the strategic reason legible once the button or hand is gone."""
        item = view_data(result)
        if not item.get("ok") or label == "组合":
            return
        now = time.monotonic()
        if (
            label == "舍牌"
            and self.last_action
            and now - self.last_action_at < 5
            and self.chained
        ):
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
        self._stale()
        self.title.setText(title)
        self.note.setText(note)

    def present(self, rect: Window, result: Analysis):
        item = view_data(result)
        self._scoreboard(result, item)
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
            if message in (OFFLINE, RETURN_TO_TABLE):
                self.last_action = ""
                self.note.setText("请手动进入四人牌桌，助手不会代为登录或选择场次。")
            elif message == RESUME:
                self.last_action = ""
                self.note.setText(
                    "若提示一直未关闭，请手动点「我回了」。"
                    if self.active
                    else "请点「我回了」。"
                )
            elif obs.settlement:
                self.last_action = ""
                self.note.setText(
                    "按 F8 可停止自动续局。" if self.active else "仅提示，请手动点击。"
                )
            needs_input = obs.modal or obs.settlement or bool(obs.board and obs.board.actions)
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
        self.note.setText(
            "   ".join(filter(None, [subtext(item), dora_label(item)])) or "等待下一帧牌桌。"
        )
        if item["action"] == "等待":
            if not visible and not self.idle.isChecked():
                self.clear()
                return
        else:
            origin = item.get("strategy") or self.labels[self.current_key]
            self.when.setText(
                "上次提示   " + time.strftime("%H:%M:%S") + "   " + winds(item) + "   " + origin
            )
            self.when.setToolTip(item.get("strategyNote") or origin)
            self.recent.setText(caption(item))
            notes = [explanation(item), dora_label(item), item.get("issue")]
            self.why.setText("  ·  ".join(filter(None, notes)) or "已标出推荐操作。")
        self.markers.present(rect, item, self.info.isChecked(), self.safe.isChecked())

    def closeEvent(self, event):
        self.closing.emit()
        self.clear()
        self.markers.close()
        event.accept()
