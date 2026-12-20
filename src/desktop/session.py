"""Schedule fresh, non-overlapping work and deliver results on the UI thread."""

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from core.contracts import Analysis, Controller, Presenter
from core.pipeline import Pipeline
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from .autoplay import SAMPLE_MS as AUTO_MS
from .capture import capture, foreground
from .clip import RecentFrames

SAMPLE_MS = 1000
CHECK_MS = 100
FRESH_SECONDS = 1.18
CLEAR_SECONDS = 1.42
RECHECK_MS = 190


class Session(QObject):
    completed = pyqtSignal(object)
    prepared = pyqtSignal(object)
    engineChanged = pyqtSignal(str, str)

    def __init__(
        self,
        pipeline: Pipeline,
        view: Presenter,
        *,
        player: Controller | None = None,
        locate=foreground,
        grab=capture,
        clock=time.monotonic,
    ):
        super().__init__()
        self.pipeline = pipeline
        self.view = view
        self.player = player
        if player is not None:
            player.changed.connect(self._mode)
        self.locate = locate
        self.grab = grab
        self.clock = clock
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="table")
        self.completed.connect(self.finish, Qt.QueuedConnection)
        self.prepared.connect(self._prepared, Qt.QueuedConnection)
        self.switching = False
        self.running = True
        self.pending = False
        self.closing = False
        self.epoch = 0
        self.target = None
        self.last_window = None
        self.shown_at = None
        self.guard = QTimer(self)
        self.guard.timeout.connect(self.review)
        self.tick = QTimer(self)
        self.tick.setTimerType(Qt.PreciseTimer)
        self.tick.timeout.connect(self.sample)
        self.clip = RecentFrames()
        self.recording = False
        self.record = QTimer(self)
        self.record.setTimerType(Qt.PreciseTimer)
        self.record.timeout.connect(self.capture_extra)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.sample)

    def start(self):
        self.review()
        self.guard.start(CHECK_MS)
        self.tick.start(SAMPLE_MS)

    def set_recording(self, enabled):
        if self.closing or self.recording == enabled:
            return
        self.recording = enabled
        self.hold_input("复核当前牌桌")
        self.invalidate()
        if enabled:
            self.record.start(self.clip.interval_ms)
        else:
            self.record.stop()
        if self.running and self.target:
            self.retry.start(1)

    def capture_extra(self):
        # Capture only. Recognition still runs once per normal analysis tick.
        if self.closing or not self.recording or not self.running or self.switching:
            return
        if not self.clip.due(self.clock()):
            return
        rect = self.target
        if not rect or (self.player is not None and self.player.busy):
            return
        if self.locate() != rect:
            self.review()
            return
        stamp = self.clock()
        try:
            image = self.grab(rect)
        except Exception:
            image = None
        if self.locate() != rect or image is None or not np.any(image[::45, ::45] > 55):
            self.clip.clear()
            return
        self.clip.push(stamp, image)

    def switch_engine(self, key, engine):
        """Invalidate old advice immediately and warm the new engine off the UI thread."""
        if self.closing or self.switching:
            engine.close()
            return
        self.switching = True
        self.hold_input("切换决策引擎")
        self.invalidate()
        work = self.executor.submit(self.pipeline.replace_engine, engine)

        def post(future):
            if not self.closing:
                self.prepared.emit((key, future))

        work.add_done_callback(post)

    def _prepared(self, payload):
        if self.closing:
            return
        key, future = payload
        self.switching = False
        error = future.exception()
        self.engineChanged.emit(key, "" if not error else "加载失败，请核对引擎及模型文件")
        if self.running:
            self.review()
            if self.target:
                self.retry.start(1)

    def _mode(self, active, note):
        interval = AUTO_MS if active else SAMPLE_MS
        if self.tick.interval() != interval:
            self.tick.setInterval(interval)
            self.guard.setInterval(40 if active else CHECK_MS)

    def set_automatic(self, enabled):
        if self.closing or self.player is None or self.player.active == enabled:
            return
        self.invalidate()
        if enabled:
            self.player.arm()
            if not self.running:
                self.hold_input("已暂停，继续后恢复")
        else:
            self.player.stop()
        if self.running and self.target is not None:
            self.retry.start(1)

    def toggle_automatic(self):
        if self.player is not None:
            self.set_automatic(not self.player.active)

    def hold_input(self, reason):
        if self.player is not None and self.player.active:
            # Older replacement controllers without hold() must still cancel
            # scheduled input. The bundled controller retains the user's mode.
            hold = getattr(self.player, "hold", None)
            if hold:
                hold(reason, context_lost=True)
            else:
                self.player.stop(reason)

    def invalidate(self, *, new_window=False):
        self.retry.stop()
        self.epoch += 1
        self.clip.clear()
        self.view.clear()
        self.shown_at = None
        if not self.closing:
            # Same queue as process(), so reset never races the tracker.
            callback = (
                self.pipeline.reset
                if new_window
                else getattr(self.pipeline, "interrupt", self.pipeline.reset)
            )
            self.executor.submit(callback)

    def set_paused(self, paused):
        if self.closing:
            return
        self.running = not paused
        if paused:
            self.hold_input("已暂停，继续后恢复")
        self.target = None
        self.invalidate()
        if paused:
            self.view.status("已暂停", "暂停期间不读取画面、不点击。F8 仍可切换自动打牌。")
        else:
            self.view.status("等待雀魂回到前台", "切回四人牌桌即可继续识别。")
            self.review()
            if self.player is not None and self.player.active:
                self.hold_input("复核当前牌桌" if self.target else "等待雀魂回到前台")

    def review(self):
        if self.closing or not self.running:
            return
        rect = self.locate()
        if self.player is not None:
            self.player.review(rect)
        if rect != self.target:
            self.target = rect
            changed = bool(rect and self.last_window is not None and rect[0] != self.last_window)
            if rect:
                self.last_window = rect[0]
            self.invalidate(new_window=changed)
            if not rect:
                self.view.status("等待雀魂回到前台", "切回四人牌桌即可继续识别。")
        if self.shown_at is not None and self.clock() - self.shown_at > CLEAR_SECONDS:
            self.view.clear()
            self.shown_at = None

    def sample(self):
        if self.closing or not self.running or self.pending or self.switching:
            return
        self.review()
        rect = self.target
        if not rect or (self.player is not None and self.player.busy):
            return
        self.retry.stop()
        epoch, stamp = self.epoch, self.clock()
        try:
            frame = self.grab(rect)
        except Exception:
            frame = None
        if frame is None or not np.any(frame[::45, ::45] > 55):
            self.hold_input("等待牌桌可见")
            self.invalidate()
            self.view.status("未能读取可见牌桌", "请保持窗口可见，并完整放在一台显示器内。")
            return
        self.pending = True
        analyze_clip = getattr(self.pipeline, "process_clip", None)
        history = self.clip.recent(stamp) if self.recording and analyze_clip else ()
        if self.recording:
            self.clip.push(stamp, frame)
        if history:
            task = self.executor.submit(analyze_clip, frame, stamp, history)
        else:
            task = self.executor.submit(self.pipeline.process, frame, stamp)
        source = frame if self.player is not None and self.player.active else None

        def post(future):
            if not self.closing:
                self.completed.emit((epoch, stamp, rect, future, source))

        task.add_done_callback(post)

    def finish(self, payload):
        self.pending = False
        epoch, stamp, rect, future, *source = payload
        if self.closing or not self.running or epoch != self.epoch:
            return
        if self.locate() != rect or self.clock() - stamp > FRESH_SECONDS:
            self.hold_input("画面过期，等待重读")
            self.invalidate()
            return
        if future.exception():
            self.hold_input("分析未完成，下一帧重试")
            self.invalidate()
            self.view.status("分析未完成", "下一帧将自动重试。")
            return
        self.shown_at = stamp
        result = future.result()
        if isinstance(result, Analysis) and result.observation.settlement:
            self.clip.clear()
        if isinstance(result, Analysis) and result.observation.modal:
            self.clip.clear()
            self.hold_input("等待弹窗关闭")
        elif self.player is not None and self.player.active and source and source[0] is not None:
            result = self.player.process(rect, result, stamp, source[0])
        elif isinstance(result, Analysis) and not result.reply.get("ok"):
            board = result.observation.board
            if board and (
                result.observation.status == "操作待确认"
                or "流局" in board.actions
                or (board.size == 13 and set(board.actions) & {"吃", "碰", "杠", "荣和"})
            ):
                # Catch menus mid-animation and avoid sampling the same dim pulse.
                self.retry.start(RECHECK_MS)
        self.view.present(rect, result)

    def close(self):
        if self.closing:
            return
        self.closing = True
        if self.player is not None and self.player.active:
            self.player.stop("已关闭")
        self.record.stop()
        self.tick.stop()
        self.guard.stop()
        self.invalidate()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.pipeline.close()
