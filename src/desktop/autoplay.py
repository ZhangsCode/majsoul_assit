"""Qt control: user-selected mode is independent of each click's validity."""

import time

from core.contracts import Pointer
from execution.planner import Planner
from execution.visual import matches, turn_timer
from recognition.settlement import RESUME
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from .capture import capture, foreground

AIM_MS = 95
# A hand tile is already a valid target at rest. Lingering here raises it
# and can open a wait preview across the area used by the action buttons.
HAND_AIM_MS = 8
SETTLE_MS = 24
RESTORE_MS = 85
PRESS_AGE = 0.68
SAMPLE_MS = 225


class Autoplay(QObject):
    changed = pyqtSignal(bool, str)
    clicked = pyqtSignal(str, object)
    pressed = pyqtSignal(str, str)
    rejected = pyqtSignal(object, object, str, object)

    def __init__(
        self, pointer: Pointer, *, locate=foreground, grab=capture, clock=time.monotonic
    ):
        super().__init__()
        self.pointer = pointer
        self.locate = locate
        self.grab = grab
        self.clock = clock
        self.active = False
        self.bound = None
        self.request = None
        self.settling = False
        self.blocked = None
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
        self.changed.emit(True, "正在切回雀魂，F8 关闭自动打牌")
        try:
            self.review(self.locate())
        except Exception:
            self.hold("等待重新定位雀魂")

    def _cancel_timers(self):
        self.timer.stop()
        self.return_timer.stop()
        self.request = None
        self.settling = False

    def stop(self, reason="已切回手动"):
        """Explicit off or application shutdown. Transient events use hold()."""
        self._cancel_timers()
        self.active = False
        self.bound = None
        self.planner.reset()
        self.blocked = None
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
            self.blocked = None
            self.planner.interrupt(reason, uncertain=uncertain)
        else:
            self.planner.cancel_offer(reason, invalidate_selection=True)
        self.changed.emit(True, reason)

    def review(self, rect):
        if not self.active:
            return
        if rect != self.bound:
            self.bound = rect
            note = "等待自动切回雀魂，F8 可关闭" if rect is None else "复核当前牌桌"
            self.hold(note, context_lost=True)
        elif self.busy:
            try:
                if self.pointer.interrupted():
                    self.hold("等待鼠标松开")
            except Exception:
                self.hold("等待鼠标状态恢复")

    def _blocked(self, rect, stamp):
        if not self.active or rect is None or self.bound != rect or self.locate() != rect:
            return "等待雀魂前台"
        if self.pointer.interrupted():
            return "等待鼠标松开"
        if not 0 <= self.clock() - stamp <= PRESS_AGE:
            return "画面过期，等待重读"
        return ""

    def _reject(self, rect, stamp, step, commit, reason, image=None, detail=None):
        stage = "按下前" if commit else "移动前"
        age = round(1000 * (self.clock() - stamp))
        self.rejected.emit(rect, image, f"{step.label} · {stage} · {reason} · {age} ms", detail)

    def _recheck(self, rect, stamp, frame, layout, step, *, commit=False):
        """Only a failed comparison shares its already acquired frame with diagnostics."""
        fresh = self.grab(rect)
        why, changed = [], []
        hover = commit and (not step.confirm or step.retry)
        if not matches(frame, fresh, layout, step, hover=hover, why=why, changed=changed):
            reason = why[0] if why else "牌面有变化"
        elif commit and step.confirm and step.retry and turn_timer(fresh) is None:
            reason = "加时倒计时已消失"
        else:
            reason = self._blocked(rect, stamp)
            if not reason:
                return True
        detail = (frame, changed[0]) if changed else None
        self._reject(rect, stamp, step, commit, reason, fresh, detail)
        if commit and why:
            self._miss(step, reason)
        else:
            self.hold(reason)
        return False

    def _miss(self, step, reason):
        # If hovering consistently changes this particular hand, avoid a
        # continuous lift/drop cycle. Never delay another draw or a menu.
        if step.kind == "hand" and not step.confirm:
            count = self.blocked[1] + 1 if self.blocked and self.blocked[0] == step.key else 1
            delay = (0, 0.95, 1.8, 2.6)[min(count - 1, 3)]
            self.blocked = step.key, count, self.clock() + delay
        self.hold(reason)

    def process(self, rect, result, stamp, frame):
        if not self.active or self.busy:
            return result
        try:
            self.review(self.locate())
            if self.bound != rect:
                return result
            blocked = self._blocked(rect, stamp)
            if blocked:
                self.hold(blocked)
                return result
            if result.observation.modal:
                self.hold("等待弹窗关闭", context_lost=True)
                return result
            pending = self.planner.pending
            clear = getattr(self.pointer, "clear_of_hand", None)
            can_check = bool(
                pending and (pending.can_confirm or pending.can_retry) and clear and clear(rect)
            )
            timer = turn_timer(frame) if can_check and pending.can_retry else None
            step = self.planner.observe(
                result, rect[-2:], stamp, pointer_clear=can_check, timer=timer
            )
            self.changed.emit(True, self.planner.note)
            if step is None:
                return self.planner.preview(result)
            if self.blocked:
                key, _, deadline = self.blocked
                if step.key != key:
                    self.blocked = None
                elif self.clock() < deadline:
                    self.planner.cancel_offer("等待手牌稳定")
                    self.changed.emit(True, self.planner.note)
                    return result
            layout = result.observation.layout
            if not self._recheck(rect, stamp, frame, layout, step):
                return result
            if step.confirm and not clear(rect):
                self.hold("鼠标已移动，复核当前选择")
                return result
            if not self.pointer.aim(rect, step.point):
                self._miss(step, "等待落点可用")
                return result
            display = self.planner.preview(result)
            self.request = (rect, stamp, frame, layout, display, step)
            self.settling = False
            aim = HAND_AIM_MS if step.kind == "hand" else AIM_MS
            self.timer.start(250 if step.label == RESUME else aim)
            return display
        except Exception:
            self.hold("校验未完成，下一帧重试")
            return result

    def _commit(self):
        if self.request is None or not self.active:
            return
        rect, stamp, frame, layout, display, step = self.request
        sending = False
        try:
            blocked = self._blocked(rect, stamp)
            if blocked:
                self._reject(rect, stamp, step, True, blocked)
                self.hold(blocked)
                return
            arrived = getattr(self.pointer, "arrived", None)
            if arrived and not arrived(rect, step.point):
                # Wait in place once. Never pull the pointer back onto a
                # target after it moved, nor send a press at a nearby pixel.
                if not self.settling:
                    self.settling = True
                    self.timer.start(SETTLE_MS)
                    return
                self._miss(step, "鼠标未到达目标，重新定位")
                return
            self.request = None
            if not self._recheck(rect, stamp, frame, layout, step, commit=True):
                return
            sending = True
            click = self.pointer.click
            if step.label == RESUME:
                click = getattr(self.pointer, "click_resume", click)
            if not click(rect, step.point):
                self._miss(step, "鼠标或窗口有变化，重新定位")
                return
            # Unlike a decision receipt, this includes a second physical press.
            label = "确认选牌" if step.confirm and not step.retry else step.label
            self.pressed.emit(label, step.move.tile if step.kind == "hand" else "")
            self.blocked = None
            self.planner.sent(step, self.clock())
            if not step.confirm or step.retry:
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
