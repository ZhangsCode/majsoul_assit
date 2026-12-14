"""Qt coordinator: bind one foreground client and recheck just before a press."""

import time

from core.contracts import Pointer
from execution.planner import Planner
from execution.visual import matches
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from .capture import capture, foreground

AIM_MS = 95
RESTORE_MS = 85
ARM_LIMIT = 45
PRESS_AGE = 0.68
SAMPLE_MS = 325


class Autoplay(QObject):
    changed = pyqtSignal(bool, str)
    clicked = pyqtSignal(str, object)

    def __init__(self, pointer: Pointer, *, locate=foreground, grab=capture, clock=time.monotonic):
        super().__init__()
        self.pointer = pointer
        self.locate = locate
        self.grab = grab
        self.clock = clock
        self.active = False
        self.bound = None
        self.started = 0
        self.focused = self.last_table = 0
        self.request = None
        self.planner = Planner()
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._commit)
        self.return_timer = QTimer(self)
        self.return_timer.setSingleShot(True)
        self.return_timer.timeout.connect(self._return)

    @property
    def busy(self):
        return self.request is not None or self.return_timer.isActive()

    def arm(self):
        if self.active:
            return
        try:
            if not self.pointer.arm():
                self.stop("F8 已被占用，未开启自动打牌")
                return
            self.active = True
            self.started = self.clock()
            self.changed.emit(True, "请在 45 秒内切回雀魂")
            self.review(self.locate())
        except Exception:
            self.stop("急停键不可用，未开启自动打牌")

    def stop(self, reason="已切回手动"):
        self.timer.stop()
        self.return_timer.stop()
        self.active = False
        self.bound = self.request = None
        self.planner.reset()
        try:
            self.pointer.disarm()
        finally:
            self.changed.emit(False, reason)

    def review(self, rect):
        if not self.active:
            return
        try:
            now = self.clock()
            # Permit a mouse click whose purpose is to bring the game to front.
            # All checks are unconditional at aim time and again at press time.
            manual = self.bound is not None and now - self.focused > 0.38
            if self.pointer.interrupted(mouse=manual):
                self.stop("已接管，自动打牌关闭")
            elif self.bound is not None and self.bound != rect:
                self.stop("窗口已切换或移动，自动打牌关闭")
            elif self.bound is None and now - self.started > ARM_LIMIT:
                self.stop("等待超时，自动打牌关闭")
            elif rect is not None and self.bound is None:
                self.bound = rect
                self.focused = self.last_table = now
                self.changed.emit(True, "等待清晰牌桌")
            elif self.bound and now - self.last_table > ARM_LIMIT:
                self.stop("未找到牌桌，自动打牌关闭")
        except Exception:
            self.stop("无法确认鼠标状态，已停止")

    def _check(self, rect, stamp):
        self.review(self.locate())
        return self.active and self.bound == rect and 0 <= self.clock() - stamp <= PRESS_AGE

    def process(self, rect, result, stamp, frame):
        if not self.active or self.busy:
            return result
        try:
            if not self._check(rect, stamp):
                if self.active:
                    self.planner.cancel_offer("画面过期，等待重读")
                    self.changed.emit(True, self.planner.note)
                return result
            b = result.observation.board
            if b and b.round and b.seat and b.size in (13, 14):
                self.last_table = stamp
            step = self.planner.observe(result, rect[-2:], stamp)
            if self.planner.stop:
                self.stop(self.planner.stop)
                return result
            self.changed.emit(True, self.planner.note)
            if step is None:
                return self.planner.preview(result)
            layout = result.observation.layout
            if not matches(frame, self.grab(rect), layout, step) or not self._check(rect, stamp):
                if self.active:
                    self.planner.cancel_offer("牌面有变化，重新核对")
                    self.changed.emit(True, self.planner.note)
                return result
            if not self.pointer.aim(rect, step.point):
                self.stop("落点受阻，自动打牌关闭")
                return result
            display = self.planner.preview(result)
            self.request = (rect, stamp, frame, layout, display, step)
            self.timer.start(AIM_MS)
            return display
        except Exception:
            self.stop("执行校验异常，已停止")
            return result

    def _commit(self):
        if self.request is None or not self.active:
            return
        rect, stamp, frame, layout, display, step = self.request
        self.request = None
        try:
            if not (
                self._check(rect, stamp)
                and matches(frame, self.grab(rect), layout, step, hover=True)
                and self._check(rect, stamp)
            ):
                if self.active:
                    self.pointer.restore()
                    self.planner.cancel_offer("落点有变化，重新核对")
                    self.changed.emit(True, self.planner.note)
                return
            if not self.pointer.click(rect, step.point):
                self.stop("鼠标或窗口有变化，自动打牌关闭")
                return
            self.planner.sent(step, self.clock())
            self.clicked.emit(step.label, display)
            self.changed.emit(True, self.planner.note)
            self.return_timer.start(RESTORE_MS)
        except Exception:
            self.stop("点击未确认，请手动接管")

    def _return(self):
        try:
            if self.active:
                self.pointer.restore()
        except Exception:
            self.stop("鼠标状态异常，已停止")
