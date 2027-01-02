"""Local, opt-in stall evidence. Nothing here can propose or perform an input."""

import base64
import json
import re
import time
from collections import deque
from pathlib import Path
from tempfile import NamedTemporaryFile

import cv2
import numpy as np
from core.contracts import SEATS, unpack
from execution.guards import ROUND_END, base
from execution.visual import turn_timer
from presentation.text import tile_name
from recognition.choices import countdown
from recognition.settlement import MATCH, OFFLINE, RESUME, waiting_for_players

NAME = re.compile(r"run-\d{8}-\d{12}-stall-\d{6,}\.html")
LIMIT = 192 * 1024**2
PRE = 10.0
INTERVAL = 0.30
ENTRY = 3.0
PAGE_LIMIT = 35.0
SILENCE = 60.0


def chi_followup(before, after):
    """Name the next pon/kan only if both the journal and exposed tiles agree."""
    if not (
        before
        and after
        and not before.warnings
        and not after.warnings
        and set(before.actions) == {"吃", "过"}
        and before.last
        and before.last.seat == 3
        and before.hand == after.hand
        and before.history
        and after.history
        and before.history.ordered
        and after.history.ordered
        and len(before.call_groups) == len(after.call_groups) == 4
    ):
        return ""
    for field in ("round", "seat", "hand_number", "honba"):
        if getattr(before, field) is None or getattr(before, field) != getattr(after, field):
            return ""
    old, new = before.history.events, after.history.events
    if not old or len(new) <= len(old) or new[: len(old)] != old:
        return ""
    tile = before.last.tile
    call = new[len(old)]
    if not (
        (old[-1].kind, old[-1].seat, old[-1].tiles) == ("discard", 3, tile)
        and call.kind == "call"
        and call.seat in (1, 2)
        and call.step == old[-1].step + 1
        and call.source == 3
        and call.taken == tile
        and unpack(before.rivers[3]) == unpack(after.rivers[3]) + [tile]
        and after.call_groups[call.seat] == before.call_groups[call.seat] + (call.tiles,)
    ):
        return ""
    meld = unpack(call.tiles)
    if len(meld) not in (3, 4) or tile not in meld or any(base(t) != base(tile) for t in meld):
        return ""
    verb = "碰" if len(meld) == 3 else "杠"
    return f"随后{SEATS[call.seat]}{verb}了上家的{tile_name(tile)}"


def lone_countdown(frame):
    """Debug only. With the time bank empty there is no golden plus."""
    h, w = frame.shape[:2]
    scale = min(h, w * 9 / 16)
    if scale < 320:
        return False
    x, y = round(w / 2 + 0.530 * scale), round(h / 2 + 0.258 * scale)
    dx, dy = round(0.048 * scale), round(0.059 * scale)
    crop = frame[y - dy : y + dy, x - dx : x + dx]
    pale = (crop.min(axis=2) > 158) & (np.ptp(crop, axis=2) < 42)
    u, v, width, height = cv2.boundingRect(pale.astype(np.uint8))
    if not (
        0.023 * scale < width < 0.068 * scale
        and 0.081 * scale < height < 0.101 * scale
        and abs(u + width / 2 - dx) < 0.009 * scale
        and abs(v + height / 2 - dy) < 0.010 * scale
        and 0.34 < pale.sum() / (width * height) < 0.65
    ):
        return False
    blue, green, red = cv2.split(crop.astype(np.int16))
    felt = (blue > red + 32) & (green > red + 10) & (red < 98)
    edge = round(0.010 * scale)
    return bool(
        felt.mean() > 0.54 and felt[:, :edge].mean() > 0.82 and felt[:, -edge:].mean() > 0.82
    )


class ClipStore:
    """Only called by the debug writer. Keep compressed, masked frames in RAM."""

    def __init__(self, home, mask, limit=LIMIT):
        self.home = home / "incidents"
        self.mask, self.limit = mask, limit
        self.clear()

    def clear(self):
        self.frames = deque(maxlen=144)
        self.size = 0

    def push(self, now, image, since, timer):
        h, w = image.shape[:2]
        if max(w, h) > 1920:
            k = 1920 / max(w, h)
            image = cv2.resize(image, None, fx=k, fy=k, interpolation=cv2.INTER_AREA)
        ok, data = cv2.imencode(".jpg", self.mask(image), [cv2.IMWRITE_JPEG_QUALITY, 89])
        if not ok:
            return
        while self.frames and self.frames[0][0] < since:
            self.size -= len(self.frames.popleft()[1])
        # Thin the timeline rather than losing the lead-in to a long stall.
        if len(self.frames) == self.frames.maxlen or self.size + len(data) > 32 * 1024**2:
            # Preserve up to eight exact recheck frames while thinning ordinary
            # samples. Keep the previous space bound even if every frame failed.
            keep = set(range(0, len(self.frames), 2))
            pinned = [i for i, (_, _, kind) in enumerate(self.frames) if kind == "复核"][-8:]
            for i in pinned:
                if i not in keep and (ordinary := keep.difference(pinned)):
                    keep.remove(min(ordinary, key=lambda j: (abs(j - i), -j)))
                    keep.add(i)
            self.frames = deque(
                (self.frames[i] for i in sorted(keep)), maxlen=self.frames.maxlen
            )
            self.size = sum(len(frame) for _, frame, _ in self.frames)
        self.frames.append((now, data, timer))
        self.size += len(data)

    def save(self, info, events, end):
        """Publish once on detection and replace atomically when the tail is ready."""
        path = self.home / info["clip"]
        if not NAME.fullmatch(info["clip"]) or not self.frames:
            return
        self.home.mkdir(exist_ok=True, parents=True)
        trigger = info["stamp"]
        since = info.get("since", trigger - PRE)

        def ms(stamp):
            return round(1000 * (stamp - trigger))

        frames = [
            [ms(t), timer, base64.b64encode(data).decode("ascii")]
            for t, data, timer in self.frames
            if t >= since
        ]
        if not frames:
            return
        timeline = [[ms(t), item] for t, item in events if t >= since]
        payload = json.dumps(
            dict(info=info, end=end, events=timeline, frames=frames),
            ensure_ascii=False,
            separators=(",", ":"),
        ).replace("<", r"\u003c")
        template = Path(__file__).with_name("incident.html").read_text("utf-8")
        page = template.replace("<!--PAYLOAD-->", payload).encode()
        if len(page) > self.limit:
            raise ValueError("异常回放超出空间限制")
        tmp = NamedTemporaryFile(dir=self.home, prefix=".clip-", delete=False)
        temp = Path(tmp.name)
        try:
            with tmp:
                tmp.write(page)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)
        size = len(page)
        for file in sorted(self.home.glob("run-*-stall-*.html"), reverse=True):
            if (
                file == path
                or not NAME.fullmatch(file.name)
                or file.is_symlink()
                or not file.is_file()
            ):
                continue
            size += file.stat().st_size
            if size > self.limit:
                file.unlink(missing_ok=True)


class Watchdog:
    """One foreground interval. Use monotonic time, not the deduplicated JSONL rows."""

    def __init__(self, clips, dispatch, log):
        self.clips, self.dispatch, self.log = clips, dispatch, log
        self.events = deque(maxlen=600)
        self.active = None
        self.gap = None
        self._clear()

    def _clear(self):
        self.events.clear()
        self.last_frame = self.last_result = self.started = None
        self.heartbeat = None
        self.turn = self.last_signal = self.page = self.progress = None
        self.last_control = self.engine = ""
        self.recent_press = None
        self.chi = self.followup = None
        self.hand_key = self.finished_hand = None
        self.last_board = self.last_press = self.readback = None
        self.last_click = ""
        self._at_table()
        self.progress_at = self.page_at = None
        self.fired = set()
        self.pressed = False
        self.idle_since = None
        self.silent_since = None
        self.returned_at = None

    def _at_table(self):
        self.wait_text = 0
        self.waiting_draw = False
        self.away_at = self.scene_at = self.scene = self.known_page = None
        self.page_press = None
        self.matching = False
        self.table_reads = 0

    def _since(self, now):
        """Keep the transition into a long wait, not just the frozen screen."""
        if self.active:
            return self.active["since"]
        start = self.away_at if self.away_at is not None else self.progress_at
        if start is None:
            return now - PRE
        return min(now - PRE, max(now - PAGE_LIMIT, start) - ENTRY)

    def _event(self, now, **item):
        self.events.append((now, item))
        since = self._since(now)
        while self.events and self.events[0][0] < since:
            self.events.popleft()

    def _save(self, end):
        if self.active:
            self.dispatch(self.clips.save, self.active, list(self.events), end)
            if end:
                self.active = None

    def reset(self, reason):
        if self.last_frame is not None:
            self._save(reason)
            self.dispatch(self.clips.clear)
        self._clear()
        self.gap = None

    def unavailable(self, now, reason):
        """Freeze only the already verified game frames. No background capture."""
        if not self.gap:
            self._save(reason)
            self.heartbeat = None
            self.gap = now, reason
            self.focus_count = 0
            self.focus_notes = []
            self.focus_saved = False
        else:
            self._freeze_focus(now)

    def focus_attempt(self, now, outcome, caption_pressed=False):
        if not self.gap:
            return
        self.focus_count += 1
        note = outcome if isinstance(outcome, str) else "已请求切回"
        if note not in self.focus_notes and len(self.focus_notes) < 8:
            self.focus_notes.append(note)
        self._freeze_focus(now, caption_pressed)

    def _freeze_focus(self, now, caption_pressed=False):
        start, reason = self.gap
        if (
            self.focus_saved
            or self.last_frame is None
            or (not caption_pressed and now - start < 10)
        ):
            return
        self.focus_saved = True
        message = reason + ("" if caption_pressed else "超过 10 秒") + "，保留离开前画面"
        if self.focus_notes:
            message += " · " + " / ".join(self.focus_notes)
        info = self.log("focus", message, now, now - start, self.engine)
        info["since"] = self.last_frame - PRE
        events = [*self.events, (now, dict(alert=message))]
        self.dispatch(self.clips.save, info, events, "中断期间未截图")
        self.dispatch(self.clips.clear)

    def _review_return(self, now, known_page):
        """A separate, bounded tail. Specific incidents own the same frames first."""
        start = self.returned_at
        if start is None:
            return
        if self.active or now - start > 6:
            self.returned_at = None
        elif known_page and now - start >= 4:
            self.returned_at = None
            message = "恢复前台后已读到" + known_page
            if self.recent_press is not None:
                message += " · 已记录点击"
            info = self.log("resumed", message, now, now - start, self.engine)
            info["since"] = start
            self.dispatch(self.clips.save, info, list(self.events), "仅含恢复后的画面")

    def blank(self, now):
        """Keep the last good frames if the *same foreground* client goes dark."""
        if self.last_frame is None:
            self.unavailable(now, "牌桌画面不可用")
        elif now - self.last_frame >= 3:
            self._trigger(now, "capture", "前台雀魂持续没有可用画面", self.last_frame)

    def control(self, now, note):
        if note != self.last_control:
            self.last_control = note
            self._event(now, control=note)

    def expired(self, now, stamp, timings, reason):
        # No state, suggested target or turn signal from an expired result.
        # Preserve the gap since the last usable analysis for the watchdog.
        self._event(now, status=reason, delay=round(1000 * (now - stamp)), timings=timings)

    def rejected(self, now, image, reason, detail=None):
        """Attach the exact failed recheck to the buffer without resetting any timer."""
        if self.gap or self.last_frame is None or now < self.last_frame:
            return
        self._event(now, rejected=reason)
        if image is not None:
            self.dispatch(self.clips.push, now, image, self._since(now), "复核")
        comparison = (detail[0], image, detail[1]) if detail and image is not None else None
        self.log("rejected", reason, now, 0, self.engine, comparison=comparison)

    def press(self, now, label, tile):
        self.chi = self.followup = None
        self.pressed = True
        self.recent_press = now
        self.finished_hand = self.hand_key if label in ROUND_END else None
        self.silent_since = now
        if self.page == label:
            # Several result screens share dark backgrounds. Even if the
            # thumbnail barely changes, start timing the next view here.
            self.away_at = now
            self.scene = self.scene_at = None
            self.matching = label == MATCH
            self.page_press = label
            if not self.matching:
                self.page_at = now
        if label in ("舍牌", "补点舍牌", "确认选牌", "立直"):
            self.last_press = now
            self.last_click = tile
        self._event(now, press=label, tile=tile)

    def _trigger(self, now, key, reason, start):
        if key in self.fired:
            return
        self.fired.add(key)
        # Only one last-resort clip per uninterrupted absence of input. A
        # more specific alert already has the evidence we would be saving.
        self.silent_since = None
        if self.active:
            self._event(now, alert=reason)
            self.idle_since = now if key in ("discard", "missed") else None
            return
        since = (start if key == "capture" else now) - PRE
        if key in ("page", "unknown", "table"):
            since = self._since(now)
        self.active = self.log(key, reason, now, now - start, self.engine)
        if key == "turn" and not self.pressed and self.chi:
            # A pon animation can hide the entire table for longer than the
            # turn signal survives. Keep the offered chi until the clip ends.
            self.followup = self.active["number"], *self.chi, ""
        self.deadline = now + 28
        self.active["since"] = since
        self._event(now, alert=reason)
        self.idle_since = now if key in ("discard", "missed") else None
        self._save("")

    def check_capture(self, clock):
        """Only use verified client frames already buffered if the GUI stops."""
        if self.heartbeat is None or self.active or self.last_frame is None:
            return
        late = clock - self.heartbeat
        if late >= 5:
            self._trigger(
                self.last_frame + late, "capture", "前台采样出现间断", self.last_frame
            )

    def _signal(self, now):
        if self.turn is None:
            self.chi = None
            self.turn = now
            self.pressed = False
            self.fired.discard("missed")
        self.last_signal = now

    def _check_call(self, now, b):
        """Preserve the original missed-input alert and add separately corroborated context."""
        if not self.followup:
            return
        number, frame, before, prior = self.followup
        if not self.active or self.active["number"] != number or self.pressed:
            self.followup = None
            return
        note = chi_followup(before, b)
        if not note or note != prior:
            self.followup = number, frame, before, note
            return
        self.followup = None
        self.active = dict(self.active, followup=note)
        self._event(now, alert=note)
        self.log("priority", note, now, 0, self.engine, incident=number, frame=frame)

    def _river(self, now, b, status):
        """Require two matching river observations. A timeout remains a hypothesis."""
        if status or b.hand_number is None or b.honba is None or not b.seat or not b.round:
            return
        # A warning about an opponent's row is not evidence against our own.
        if any(w.kind not in ("river", "meld") or w.seat not in (1, 2, 3) for w in b.warnings):
            return
        key = b.round, b.hand_number, b.honba, b.seat
        river = unpack(b.rivers[0])
        if self.last_board:
            previous, old, locked, right, start = self.last_board
            if previous == key and old != river and self.readback != river:
                # The animation of an arm can shorten or reorder our river for
                # one frame. Don't lose the last visible draw or click to it.
                self.readback = river
                return
            added = previous == key and len(river) == len(old) + 1 and river[:-1] == old
            if added and locked and b.riichi[0]:
                # The client, not the assistant, plays subsequent riichi draws.
                self.silent_since = now
            if added and not locked:
                actual = river[-1]
                self._event(now, control="自家牌河新增 " + actual)
                same_right = " · 与最右牌一致" if actual == right else ""
                if self.last_press is None and not b.riichi[0]:
                    why = "自家牌河新增弃牌，未记录到舍牌点击"
                    self.fired.discard("discard")
                    self._trigger(now, "discard", why + same_right, start)
                elif self.last_click and self.last_click != actual:
                    why = f"提交 {self.last_click}，牌河读到 {actual}"
                    self.fired.discard("discard")
                    self._trigger(now, "discard", why + same_right, start)
            if previous != key or old != river or now - start > 35:
                self.last_press, self.last_click = None, ""
            elif b.size == 13 and right:
                # Ignore a brief animation with missing tiles before the river updates.
                if now - start < 1.5:
                    return
        self.readback = None
        right = unpack(b.hand)[-1] if b.size == 14 else ""
        self.last_board = key, river, b.riichi[0], right, now

    def _page_reason(self, name):
        if name == "modal":
            return "弹窗持续遮挡"
        if name == MATCH:
            return "续局确认框长时间未关闭"
        if self.page_press == name:
            return f"已点{name}，页面仍未关闭"
        return f"已识别{name}，未记录到点击"

    def _tick(self, now):
        anchor = self.last_result if self.last_result is not None else self.started
        if anchor is None:
            return
        if now - anchor >= 3:
            self._trigger(now, "analysis", "持续取到画面，但分析没有返回", anchor)
        if self.turn is not None:
            if now - self.last_signal > 1.25:
                self.turn = None
                self.fired.discard("turn")
            elif now - self.turn >= 2.5 and (
                self.recent_press is None or now - self.recent_press >= 2.5
            ):
                message = "点击后仍在等待操作" if self.pressed else "轮到操作，尚未提交"
                self._trigger(now, "turn", message, self.turn)
        if self.page_at is not None and self.page != "unknown" and "unknown" not in self.fired:
            delay = 15 if self.page == MATCH else 5
            if now - self.page_at >= delay:
                self._trigger(now, "page", self._page_reason(self.page), self.page_at)
        # The very same reward screen may alternate between an OCR result,
        # an unidentified page and a single reading of the table behind it.
        # Don't give it a new timeout on each label change.
        if (
            self.away_at is not None
            and self.page
            and not self.fired.intersection({"page", "unknown"})
        ):
            # After the actual rematch click the loading art can remain
            # identical while the thin progress bar moves for 15+ seconds.
            # A still-visible confirmation dialog retains its own timeout.
            loading = self.matching and self.page == "unknown"
            stable = 15 if self.known_page == MATCH else 14
            if now - self.away_at >= PAGE_LIMIT:
                reason = "续局后长时间未回到牌桌" if loading else "长时间未能回到牌桌"
                self._trigger(now, "unknown", reason, self.away_at)
            elif not loading and self.scene_at is not None and now - self.scene_at >= stable:
                name = self.known_page
                if self.page == "unknown" and self.wait_text >= 2:
                    message = "结算页显示「等待其他玩家确认」"
                elif not name or (self.page == "unknown" and now - self.page_at >= 2):
                    message = "画面长时间没有变化 · 未识别页面"
                else:
                    message = self._page_reason(name)
                self._trigger(now, "page", message, self.scene_at)
        if self.progress_at is not None and self.page is None and now - self.progress_at >= 25:
            message = "牌山及四家牌河长时间没有进展"
            if self.waiting_draw and self.turn is None:
                message += " · 当前等候摸牌，未见自家操作按钮"
            self._trigger(now, "table", message, self.progress_at)
        if self.silent_since is not None and now - self.silent_since >= SILENCE:
            self.fired.discard("idle")
            self._trigger(now, "idle", "长时间未记录到点击或立直后摸切", self.silent_since)
        if self.active:
            # The exposed meld may settle just as the normal three-second tail ends.
            tail = 4 if self.followup else 3
            if self.idle_since is not None and now - self.idle_since >= tail:
                self._save("已观察到后续画面")
            elif now >= self.deadline:
                self._save("已到录制时限")

    def due(self, now):
        return bool(self.gap) or self.last_frame is None or now - self.last_frame >= INTERVAL

    def frame(self, now, image, engine, confirmed_notice=False):
        if not self.due(now) and not (confirmed_notice and now > self.last_frame):
            return
        if self.gap:
            start, reason = self.gap
            self._freeze_focus(now)
            saved = self.focus_saved
            if self.focus_count:
                reason += f" · 请求切回 {self.focus_count} 次 · " + " / ".join(self.focus_notes)
            self.reset("已恢复前台")
            if saved:
                self.returned_at = now
            if now - start >= 3:
                self.log("gap", reason, now, now - start, engine)
        self.engine = engine
        self.heartbeat = time.monotonic()
        if self.started is None:
            self.started = self.silent_since = now
        timer = turn_timer(image) is not None
        if not timer and (countdown(image) or lone_countdown(image)):
            timer = "倒计时"
        # Ignore isolated sparkles. A change of page (e.g. from scores to
        # rewards) should restart the short wait, even without a known title.
        if self.away_at is not None:
            if self.page == "unknown" and waiting_for_players(image):
                self.wait_text += 1
            else:
                self.wait_text = 0
            step = max(1, image.shape[0] // 36)
            scene = cv2.resize(image[::step, ::step], (50, 28))
            if self.scene is None or cv2.absdiff(scene, self.scene).mean() > 22:
                self.scene_at = now
                self.scene = scene
        if self.last_frame is not None and now - self.last_frame >= 3:
            if not self.active:
                self._trigger(now, "capture", "前台采样出现间断", self.last_frame)
            # No images while the UI stopped. Give the resumed table time to
            # show its new river before finalizing the file.
            self.deadline = max(self.deadline, now + 3.5)
            self._at_table()
            self.progress_at = self.page_at = None
            self.progress = self.page = None
            self.fired.discard("capture")
            self.last_result = now
        self.dispatch(self.clips.push, now, image, self._since(now), timer)
        self.last_frame = now
        if timer and self.page in (None, "unknown"):
            self._signal(now)
        self._tick(now)

    def observe(self, now, stamp, result, frame_id):
        obs, reply = result.observation, result.reply
        b = obs.board
        verified = sorted(obs.layout.verified)
        live = bool(b and (verified or (b.round and b.seat and b.remaining is not None)))
        page = (
            obs.settlement.action
            if obs.settlement
            else ("modal" if obs.modal else None if live else "unknown")
        )
        prompt = bool(verified or obs.layout.choices or (b and b.actions))
        # A winning hand can stay visible after the prompt vanishes. Suppress
        # only that hand as a signal. Buttons and timers are still independent.
        if live:
            self.hand_key = (b.round, b.seat, b.hand_number, b.honba, b.hand, b.melds)
        draw = bool(
            live and b.size == 14 and not b.riichi[0] and self.hand_key != self.finished_hand
        )
        self.last_result = now
        self.fired.discard("analysis")
        self._event(
            now,
            status=obs.status or ("牌桌" if live else "未识别"),
            frame=frame_id,
            delay=round(1000 * (now - stamp)),
            timings=result.timings,
            action=reply.get("action", ""),
            tile=reply.get("tile", ""),
            message=str(reply.get("message") or "")[:96],
            detail=str(reply.get("strategyNote") or reply.get("reason") or "")[:96],
            warnings=[w.to_wire() for w in b.warnings] if b else [],
            buttons=verified,
            choices=[" ".join(c.tiles) for c in obs.layout.choices],
            incoming=f"{SEATS[b.last.seat]} {b.last.tile}" if b and b.last else "",
            riichi=bool(b and b.riichi[0]),
            controller=self.last_control,
            hand=b.hand if b else "",
            remaining=b.remaining if b else None,
            river=b.rivers[0] if b else "",
            strategy=reply.get("strategy", ""),
        )
        changed = False
        if page != self.page:
            self.page, self.page_at = page, now if page else None
        if live:
            if self.away_at is not None:
                self.table_reads += 1
                if self.table_reads >= 2:
                    self._at_table()
                    self.fired.difference_update({"page", "unknown", "away"})
                    changed = True
            # A combination menu covers our second river row. Do not let a
            # temporary shorter reading become the new discard baseline.
            if not obs.layout.uncertain_controls and not obs.layout.choices:
                self._river(now, b, obs.status)
            progress = (
                b.round,
                b.hand_number,
                b.honba,
                b.remaining,
                tuple(len(unpack(r)) for r in b.rivers),
            )
            if progress != self.progress:
                self.progress, self.progress_at = progress, now
                self.fired.discard("table")
                changed = self.away_at is None
        else:
            self.table_reads = 0
            if self.away_at is None:
                self.away_at = now
            # A single misread of another heading cannot re-arm a frozen page.
            if (
                page != "unknown"
                and page != self.known_page
                and (not self.known_page or now > self.page_at)
            ):
                changed = self.known_page is not None
                self.known_page = page
                if page != MATCH:
                    self.matching = False
                if changed:
                    # A transient blocker can appear for several frames after
                    # pressing OK. Do not erase the receipt if the same page
                    # immediately reappears, or transfer it to another page.
                    if (
                        page not in ("modal", self.page_press)
                        or self.recent_press is None
                        or now - self.recent_press > 2
                    ):
                        self.page_press = None
                    if self.fired.intersection({"page", "unknown"}):
                        self.away_at = self.page_at
                        self.fired.difference_update({"page", "unknown"})
                    self.scene_at = now
            self.progress = self.progress_at = None
            if obs.settlement:
                self.last_board = self.last_press = self.readback = None
                self.last_click = ""
            if page in (OFFLINE, RESUME):
                key, reason = (
                    ("offline", "雀魂提示长时间未操作，已强制下线")
                    if page == OFFLINE
                    else ("away", "雀魂提示离开，已切换为自动摸切")
                )
                if key not in self.fired:
                    self._save(reason)
                    self._trigger(now, key, reason, stamp)
                changed = False
                self.fired.add("page")
        self.waiting_draw = bool(
            live
            and b.size == 13
            and not prompt
            and not obs.status
            and reply.get("action") == "等待"
        )
        if prompt or draw:
            self._signal(now)
            if set(verified) == {"吃", "过"} and b and b.last and b.last.seat == 3:
                previous = self.chi[0] if self.chi and self.chi[1] == b else None
                self.chi = frame_id or previous, b
            else:
                self.chi = None
        elif live and not obs.status and b.size == 13 and self.turn is not None:
            if not self.pressed and self.last_signal - self.turn >= 1.0:
                self._trigger(now, "missed", "操作窗口消失，未记录到点击", self.turn)
                if self.chi and self.active and self.active["type"] in ("missed", "turn"):
                    self.followup = self.active["number"], *self.chi, ""
            self.turn = None
            self.fired.discard("turn")
            changed = True
        self._check_call(now, b if live and not obs.status else None)
        if self.active and self.idle_since is None:
            if (changed and not (prompt or draw)) or self.active["type"] in (
                "analysis",
                "capture",
            ):
                self.idle_since = now
        self._tick(now)
        self._review_return(
            now, "牌桌" if live and not obs.status else page if obs.settlement else None
        )
