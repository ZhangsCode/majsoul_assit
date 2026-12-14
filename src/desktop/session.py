"""Schedule fresh, non-overlapping work and deliver results on the UI thread."""

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from core.contracts import Controller, Presenter
from core.pipeline import Pipeline
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from .autoplay import SAMPLE_MS as AUTO_MS
from .capture import capture, foreground

SAMPLE_MS = 1000
CHECK_MS = 100
FRESH_SECONDS = 1.18
CLEAR_SECONDS = 1.42


class Session(QObject):
    completed = pyqtSignal(object)

    def __init__(
        self,
        pipeline: Pipeline,
        view: Presenter,
        *,
        player: Controller | None = None,
        locate=foreground,
        grab=capture,
        clock=time.monotonic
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
        self.running = True
        self.pending = False
        self.closing = False
        self.epoch = 0
        self.target = None
        self.shown_at = None
        self.guard = QTimer(self)
        self.guard.timeout.connect(self.review)
        self.tick = QTimer(self)
        self.tick.setTimerType(Qt.PreciseTimer)
        self.tick.timeout.connect(self.sample)

    def start(self):
        self.review()
        self.guard.start(CHECK_MS)
        self.tick.start(SAMPLE_MS)

    def _mode(self, active, note):
        interval = AUTO_MS if active else SAMPLE_MS
        if self.tick.interval() != interval:
            self.tick.setInterval(interval)
            self.guard.setInterval(40 if active else CHECK_MS)

    def set_automatic(self, enabled):
        if self.closing or not self.running or self.player is None:
            return
        self.invalidate()
        if enabled:
            self.player.arm()
        else:
            self.player.stop()

    def stop_input(self, reason):
        if self.player is not None and self.player.active:
            self.player.stop(reason)

    def invalidate(self):
        self.epoch += 1
        self.view.clear()
        self.shown_at = None
        if not self.closing:
            # Same queue as process(), so reset never races the tracker.
            self.executor.submit(self.pipeline.reset)

    def set_paused(self, paused):
        if self.closing:
            return
        self.running = not paused
        self.stop_input("已暂停，自动打牌关闭")
        self.target = None
        self.invalidate()
        if paused:
            self.view.status("已暂停", "暂停期间不读取画面。")
        else:
            self.view.status("等待雀魂回到前台", "切回四人牌桌即可继续识别。")
            self.review()

    def review(self):
        if self.closing or not self.running:
            return
        rect = self.locate()
        if self.player is not None:
            self.player.review(rect)
        if rect != self.target:
            self.target = rect
            self.invalidate()
            if not rect:
                self.view.status("等待雀魂回到前台", "切回四人牌桌即可继续识别。")
        if self.shown_at is not None and self.clock() - self.shown_at > CLEAR_SECONDS:
            self.view.clear()
            self.shown_at = None

    def sample(self):
        if self.closing or not self.running or self.pending:
            return
        self.review()
        rect = self.target
        if not rect or (self.player is not None and self.player.busy):
            return
        epoch, stamp = self.epoch, self.clock()
        try:
            frame = self.grab(rect)
        except Exception:
            frame = None
        if frame is None or not np.any(frame[::45, ::45] > 55):
            self.stop_input("无法读取牌桌，自动打牌关闭")
            self.invalidate()
            self.view.status("未能读取可见牌桌", "请保持窗口可见，并完整放在一台显示器内。")
            return
        self.pending = True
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
            self.stop_input("画面过期，自动打牌关闭")
            self.invalidate()
            return
        if future.exception():
            self.stop_input("分析异常，自动打牌关闭")
            self.invalidate()
            self.view.status("分析未完成", "下一帧将自动重试。")
            return
        self.shown_at = stamp
        result = future.result()
        if self.player is not None and self.player.active and source and source[0] is not None:
            result = self.player.process(rect, result, stamp, source[0])
        self.view.present(rect, result)

    def close(self):
        if self.closing:
            return
        self.closing = True
        self.stop_input("已关闭")
        self.tick.stop()
        self.guard.stop()
        self.invalidate()
        self.executor.shutdown(wait=True, cancel_futures=True)
        self.pipeline.close()
