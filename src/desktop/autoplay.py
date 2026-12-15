"""Qt control: user-selected mode is independent of each click's validity."""

import time

from core.contracts import Pointer
from execution.planner import Planner
from execution.visual import matches
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from .capture import capture, foreground

AIM_MS = 95
RESTORE_MS = 85
PRESS_AGE = 0.68
SAMPLE_MS = 225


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
        except Exception:
            self.stop("F8 不可用，未开启自动打牌")
            return
        self.active = True
        self.changed.emit(True, "等待雀魂回到前台")
        try:
            self.review(self.locate())
        except Exception:
            self.hold("等待重新定位雀魂")

    def _cancel_timers(self):
        self.timer.stop()
        self.return_timer.stop()
        self.request = None

    def stop(self, reason="已切回手动"):
        """Explicit off or application shutdown. Transient events use hold()."""
        self._cancel_timers()
        self.active = False
        self.bound = None
        self.planner.reset()
        try:
            self.pointer.disarm()
        finally:
            self.changed.emit(False, reason)

    def hold(self, reason, *, context_lost=False, uncertain=None):
        """Drop all coordinates now. Resume only through two fresh observations."""
        if not self.active:
            return
        self._cancel_timers()
        try:
            self.pointer.restore()
        except Exception:
            reason = "等待鼠标状态恢复"
        if context_lost or uncertain is not None:
            self.planner.interrupt(reason, uncertain=uncertain)
        else:
            self.planner.cancel_offer(reason, invalidate_selection=True)
        self.changed.emit(True, reason)

    def review(self, rect):
        if not self.active:
            return
        if rect != self.bound:
            self.bound = rect
            note = "等待雀魂回到前台" if rect is None else "复核当前牌桌"
            self.hold(note, context_lost=True)
        elif self.busy:
            try:
                if self.pointer.interrupted():
                    self.hold("等待鼠标松开")
            except Exception:
                self.hold("等待鼠标状态恢复")

    def _check(self, rect, stamp):
        return (
            self.active
            and rect is not None
            and self.bound == rect == self.locate()
            and not self.pointer.interrupted()
            and 0 <= self.clock() - stamp <= PRESS_AGE
        )

    def process(self, rect, result, stamp, frame):
        if not self.active or self.busy:
            return result
        try:
            self.review(self.locate())
            if self.bound != rect:
                return result
            if not self._check(rect, stamp):
                self.hold("等待新画面和可用鼠标")
                return result
            if result.observation.modal:
                self.hold("等待弹窗关闭", context_lost=True)
                return result
            pending = self.planner.pending
            clear = getattr(self.pointer, "clear_of_hand", None)
            can_check = bool(pending and pending.can_confirm and clear and clear(rect))
            step = self.planner.observe(result, rect[-2:], stamp, pointer_clear=can_check)
            self.changed.emit(True, self.planner.note)
            if step is None:
                return self.planner.preview(result)
            layout = result.observation.layout
            if not matches(frame, self.grab(rect), layout, step) or not self._check(rect, stamp):
                self.hold("牌面有变化，重新核对")
                return result
            if step.confirm and not clear(rect):
                self.hold("鼠标已移动，复核当前选择")
                return result
            if not self.pointer.aim(rect, step.point):
                self.hold("等待落点可用")
                return result
            display = self.planner.preview(result)
            self.request = (rect, stamp, frame, layout, display, step)
            self.timer.start(AIM_MS)
            return display
        except Exception:
            self.hold("校验未完成，下一帧重试")
            return result

    def _commit(self):
        if self.request is None or not self.active:
            return
        rect, stamp, frame, layout, display, step = self.request
        self.request = None
        sending = False
        try:
            if not (
                self._check(rect, stamp)
                and matches(frame, self.grab(rect), layout, step, hover=not step.confirm)
                and self._check(rect, stamp)
            ):
                self.hold("落点有变化，重新核对")
                return
            sending = True
            if not self.pointer.click(rect, step.point):
                self.hold("鼠标或窗口有变化，重新定位")
                return
            self.planner.sent(step, self.clock())
            if not step.confirm:
                self.clicked.emit(step.label, display)
            self.changed.emit(True, self.planner.note)
            self.return_timer.start(RESTORE_MS)
        except Exception:
            # A down event may have reached Windows. Never retry an uncertain press.
            self.hold("复核操作结果", uncertain=step if sending else None)

    def _return(self):
        try:
            if self.active:
                self.pointer.restore()
        except Exception:
            self.hold("等待鼠标状态恢复")
