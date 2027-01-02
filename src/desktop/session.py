"""Schedule fresh, non-overlapping work and deliver results on the UI thread."""

import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
from core.contracts import Analysis, Controller, Observation, Presenter
from core.pipeline import Pipeline, unavailable
from recognition.settlement import OFFLINE, RESUME, RETURN_TO_TABLE
from PyQt5.QtCore import QObject, Qt, QTimer, pyqtSignal

from .autoplay import SAMPLE_MS as AUTO_MS
from .capture import WindowCovered, capture, foreground
from .clip import RecentFrames

SAMPLE_MS = 1000
CHECK_MS = 100
FRESH_SECONDS = 1.18
CLEAR_SECONDS = 1.42
RECHECK_MS = 190
REFOCUS_SECONDS = 3.0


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
        debug=None,
        locate=foreground,
        refocus=None,
        grab=capture,
        clock=time.monotonic,
    ):
        super().__init__()
        self.pipeline = pipeline
        self.view = view
        self.player = player
        self.debug = debug
        if player is not None:
            player.changed.connect(self._mode)
            if hasattr(player, "pressed"):
                player.pressed.connect(self._pressed)
            if hasattr(player, "rejected"):
                player.rejected.connect(self._rejected)
        self.locate = locate
        self.refocus = refocus
        self.focus_at = None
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
        self.offline = False
        self.covered = False
        self.fallback_at = None
        self.deal_at = None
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

    @property
    def watching(self):
        return bool(
            self.debug
            and self.debug.enabled
            and self.player
            and self.player.active
            and not self.closing
            and self.running
            and not self.switching
        )

    def _trace(self, event, *args):
        # Diagnostics must never prevent a press or keep an expired frame alive.
        if self.watching:
            try:
                self.debug.trace(event, *args)
            except Exception:
                self.debug.errors += 1

    def _pressed(self, label, tile):
        self._trace("press", self.clock(), label, tile)

    def _rejected(self, rect, image, reason, detail=None):
        """The pointer already sampled this frame. Never sample a second time here."""
        if not self.watching or self.offline or self.covered or rect != self.target:
            return
        try:
            if self.locate() != rect:
                return
            if image is not None and (
                image.shape[:2] != rect[-2:][::-1] or not np.any(image[::45, ::45] > 55)
            ):
                image = None
            self._trace("rejected", self.clock(), image, reason, detail)
        except Exception:
            self.debug.errors += 1

    def _capture_trace(self, stamp, image):
        if self.watching:
            config = getattr(getattr(self.pipeline, "engine", None), "config", None)
            self._trace("frame", stamp, image, getattr(config, "key", ""))

    def _sync_recording(self):
        enabled = self.recording or self.watching
        if enabled and not self.record.isActive():
            self.record.start(self.clip.interval_ms)
        elif not enabled:
            self.record.stop()

    def set_debug(self, enabled):
        self.debug.enable(enabled)
        if enabled and self.player:
            self._record_mode(self.player.active)
        self._sync_recording()

    def set_recording(self, enabled):
        if self.closing or self.recording == enabled:
            return
        self._trace("reset", "切换去反光")
        self.recording = enabled
        self.hold_input("复核当前牌桌")
        self.invalidate()
        self._sync_recording()
        if self.running and self.target:
            self.retry.start(1)

    def capture_extra(self):
        # Capture only. Recognition still runs once per normal analysis tick.
        if self.closing or not self.running or self.switching or self.offline:
            return
        now = self.clock()
        extra = self.watching and self.debug.stalls.due(now)
        if not extra and not (self.recording and self.clip.due(now)):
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
        except WindowCovered:
            self._covered(stamp)
            return
        except Exception:
            image = None
        if self.locate() != rect:
            self.review()
            return
        if image is None or not np.any(image[::45, ::45] > 55):
            self.clip.clear()
            self._trace("blank", stamp)
            return
        self._capture_trace(stamp, image)
        if self.recording:
            self.clip.push(stamp, image)

    def switch_engine(self, key, engine):
        """Invalidate old advice immediately and warm the new engine off the UI thread."""
        if self.closing or self.switching:
            engine.close()
            return
        self._trace("reset", "切换引擎")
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

    def _record_mode(self, active):
        if not self.closing and self.debug and self.debug.enabled:
            try:
                self.debug.mode(active)
            except Exception:
                self.debug.errors += 1

    def _mode(self, active, note):
        self._record_mode(active)
        if not self.recording:
            self._sync_recording()
        self._trace("control", self.clock(), note)
        interval = AUTO_MS if active else SAMPLE_MS
        if self.tick.interval() != interval:
            self.tick.setInterval(interval)
            self.guard.setInterval(40 if active else CHECK_MS)

    def set_automatic(self, enabled):
        if self.closing or self.player is None or self.player.active == enabled:
            return
        self._trace("reset", "切换手动")
        self.invalidate()
        self._reset_focus()
        if enabled:
            self.player.arm()
            if not self.running:
                self.hold_input("已暂停，继续后恢复")
            elif self.player.active and self.refocus:
                self.focus_at = self.clock()
                self.review()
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
        self.fallback_at = None
        self.deal_at = None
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
        self._trace("reset", "已暂停")
        self.running = not paused
        if not self.recording:
            self._sync_recording()
        self._reset_focus()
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
                self.hold_input("复核当前牌桌" if self.target else "等待自动切回雀魂")

    def _reset_focus(self):
        self.focus_at = None
        reset = getattr(self.refocus, "reset", None)
        if reset:
            reset()

    def _review_focus(self, rect):
        if rect is not None or not self.refocus or not self.player or not self.player.active:
            if self.focus_at is not None:
                self._reset_focus()
            return
        now = self.clock()
        if self.focus_at is None:
            self.focus_at = now + REFOCUS_SECONDS
        elif now >= self.focus_at and not self.switching:
            self.focus_at = now + REFOCUS_SECONDS
            outcome = self.refocus(self.last_window)
            self._trace(
                "focus_attempt",
                now,
                outcome,
                getattr(self.refocus, "caption_pressed", False) is True,
            )

    def review(self):
        if self.closing or not self.running:
            return
        rect = self.locate()
        if self.player is not None:
            self.player.review(rect)
        if rect != self.target:
            self.covered = False
            if not rect:
                self._trace("unavailable", self.clock(), "雀魂离开前台")
            elif self.target and rect != self.target:
                self._trace("reset", "客户区变化")
            self.target = rect
            changed = bool(
                rect and self.last_window is not None and rect[0] != self.last_window
            )
            if rect:
                self.last_window = rect[0]
            self.invalidate(new_window=changed)
            if not rect:
                self.view.status("等待雀魂回到前台", "切回四人牌桌即可继续识别。")
        # Cancel stale clicks and frames before requesting activation. Only a
        # subsequent, independent foreground check may re-establish the target.
        self._review_focus(rect)
        if self.shown_at is not None and self.clock() - self.shown_at > CLEAR_SECONDS:
            self.view.clear()
            self.shown_at = None

    def _covered(self, stamp):
        self._trace("unavailable", stamp, "雀魂窗口被遮挡")
        if self.covered:
            return
        self.covered = True
        self.hold_input("等待遮挡消失")
        self.invalidate()
        self.view.status("雀魂窗口被遮挡", "遮挡期间不截图、不点击，移开后自动重新核对。")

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
        except WindowCovered:
            self._covered(stamp)
            return
        except Exception:
            frame = None
        if self.locate() != rect:
            self.review()
            return
        if frame is None or not np.any(frame[::45, ::45] > 55):
            self._trace("blank", stamp)
            if self.debug is not None:
                self.debug.fault("牌桌画面不可用")
            self.hold_input("等待牌桌可见")
            self.invalidate()
            self.view.status("未能读取可见牌桌", "请保持窗口可见，并完整放在一台显示器内。")
            return
        self.covered = False
        # A confirmed disconnect can briefly reveal a sign-in form. During
        # recovery only retain a frame *after* recognizing the dialog or table.
        if not self.offline:
            self._capture_trace(stamp, frame)
        self.pending = True
        analyze_clip = getattr(self.pipeline, "process_clip", None)
        history = self.clip.recent(stamp) if self.recording and analyze_clip else ()
        if self.recording and not self.offline:
            self.clip.push(stamp, frame)
        if history:
            task = self.executor.submit(analyze_clip, frame, stamp, history)
        else:
            task = self.executor.submit(self.pipeline.process, frame, stamp)
        diagnose = self.debug is not None and self.debug.enabled
        source = frame if diagnose or (self.player is not None and self.player.active) else None
        before = history[min(2, len(history) - 1)] if diagnose and history else None

        def post(future):
            if not self.closing:
                self.completed.emit((epoch, stamp, rect, future, source, before))

        task.add_done_callback(post)

    def _dealing(self, result, stamp):
        """The dealer's fourteenth tile becomes readable before input opens."""
        b = result.observation.board if isinstance(result, Analysis) else None
        if (
            not b
            or b.seat != "E"
            or b.remaining != 69
            or b.size != 14
            or b.actions
            or any(b.rivers)
            or any(b.calls)
            or b.melds
            or not result.reply.get("ok")
            or result.reply.get("action") != "打"
        ):
            if not b or b.remaining != 69 or any(b.rivers) or b.actions:
                self.deal_at = None
            return False
        if self.deal_at is None:
            self.deal_at = stamp
        return stamp - self.deal_at < 0.60

    def _recovering(self, engine, result, stamp):
        """One bounded chance to recover a clear Mortal frame before a rule click."""
        if engine != "mortal" or not isinstance(result, Analysis):
            return False
        b, r = result.observation.board, result.reply
        if not b or not r.get("ok") or r.get("action") in {"等待", "自摸", "荣和"}:
            return False
        if r.get("strategy") != "日麻规则":
            return False
        if not b.history or b.history.opening:
            # An in-progress menu already has a checked follow-up. Do not
            # slow it down or lose the executor's selection evidence.
            pending = getattr(getattr(self.player, "planner", None), "pending", None)
            if pending:
                return False
            # Use a time bound independent of flickering tile codes and OCR.
            # Do not restart this window on another bad frame or a different reason.
            if self.fallback_at is None or stamp - self.fallback_at > 5:
                self.fallback_at = stamp
            return stamp - self.fallback_at < (0.45 if b.actions else 0.80)
        return False

    def finish(self, payload):
        self.pending = False
        epoch, stamp, rect, future, *source = payload
        if self.closing or not self.running or epoch != self.epoch:
            return
        same_window = self.locate() == rect
        now = self.clock()
        if not same_window or now - stamp > FRESH_SECONDS:
            if self.debug is not None and now - stamp > FRESH_SECONDS:
                reason = "画面过期"
                if (
                    same_window
                    and self.watching
                    and not future.cancelled()
                    and not future.exception()
                ):
                    late = future.result()
                    if isinstance(late, Analysis):
                        if str(late.reply.get("message", "")).startswith("决策超时"):
                            reason = "画面过期 · 决策超时"
                        self._trace("expired", now, stamp, late.timings, reason)
                self.debug.fault(reason)
            self.hold_input("画面过期，等待重读")
            self.invalidate()
            self.review()
            return
        if future.exception():
            if self.debug is not None:
                self.debug.fault("分析异常 · " + type(future.exception()).__name__)
            self.hold_input("分析未完成，下一帧重试")
            self.invalidate()
            self.view.status("分析未完成", "下一帧将自动重试。")
            return
        self.shown_at = stamp
        result = future.result()
        original = result
        config = getattr(getattr(self.pipeline, "engine", None), "config", None)
        engine = getattr(config, "key", "")
        if isinstance(result, Analysis):
            obs = result.observation
            notice = obs.settlement.action if obs.settlement else None
            if notice == OFFLINE or (notice == RESUME and not self.offline):
                self.offline = notice == OFFLINE
                if source and source[0] is not None:
                    self._trace("frame", stamp, source[0], engine, True)
            elif self.offline:
                b = obs.board
                if not (
                    b
                    and b.round
                    and b.seat
                    and b.hand_number
                    and b.remaining is not None
                    and b.size in (13, 14)
                    and not obs.modal
                    and not obs.settlement
                ):
                    self.clip.clear()
                    self._trace("reset", RETURN_TO_TABLE)
                    self.hold_input(RETURN_TO_TABLE)
                    self.view.present(
                        rect,
                        unavailable(
                            Observation(status=RETURN_TO_TABLE, modal=True), RETURN_TO_TABLE
                        ),
                    )
                    return
                self._trace("reset", "已回到牌桌")
                self.offline = False
                if source and source[0] is not None:
                    self._capture_trace(stamp, source[0])
        if isinstance(result, Analysis) and result.observation.settlement:
            self.clip.clear()
        if isinstance(result, Analysis) and result.observation.modal:
            self.clip.clear()
            self.hold_input("等待弹窗关闭")
        elif (
            self.player is not None and self.player.active and source and source[0] is not None
        ):
            if self._dealing(result, stamp):
                self.player.hold("等待庄家发牌动画结束")
                self.retry.start(RECHECK_MS)
            elif self._recovering(engine, result, stamp):
                self.player.hold("复读牌面，等待 Mortal")
                self.retry.start(RECHECK_MS)
            else:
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
        if (
            self.debug is not None
            and self.debug.enabled
            and isinstance(result, Analysis)
            and source
        ):
            previous_id = self.debug.seq
            self.debug.record(
                engine,
                original,
                stamp,
                *source,
                continuation=result.continuation,
                automatic=bool(self.player and self.player.active),
                control=getattr(getattr(self.player, "planner", None), "note", ""),
            )
            row = self.debug.last_frame
            if row is None or row <= previous_id:
                row = None
            self._trace("observe", self.clock(), stamp, result, row)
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
        if self.debug is not None:
            self.debug.close()
