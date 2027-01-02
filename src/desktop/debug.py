"""Opt-in, local diagnostic evidence. Never feeds the decision or click path."""

import json
import re
import time
from collections import Counter, deque
from datetime import datetime
from functools import partial
from pathlib import Path
from queue import Queue, Empty, Full
from threading import RLock, Thread

import cv2
from recognition.settlement import OFFLINE, RESUME, read_settlement

from .incidents import ClipStore, Watchdog

HOME = Path(__file__).resolve().parents[2] / "local" / "debug"
LIMIT = 256 * 1024**2
OWN_FILE = re.compile(r"^run-\d{8}-\d{12}-\d{4}(?:\.jsonl|-\d{6}(?:-before)?\.png)$")
MORTAL = "Mortal 本地"
# Compare against the reply's actual strategy, never just the dropdown label.
ORIGINS = {
    "rules": "日麻规则",
    "kobalab": "Kobalab 牌效",
    "jianyang": "JianYangAI",
    "mortal": MORTAL,
    "akagi": "Akagi 云端",
}


def masked(image):
    """Cover known four-player nameplates. Retain the table at native resolution."""
    pic = image.copy()
    h, w = pic.shape[:2]
    s = min(w * 9 / 16, h)
    # Ranking-name masks cut through both notices. Preserve only the
    # verified center of the dialog so its wording remains replayable.
    target = read_settlement(image)
    if target and target.action in (OFFLINE, RESUME):
        x, y = w // 2, h // 2
        dx, dy = round(s * 0.34), round(s * 0.19)
        pic[:] = 0
        pic[y - dy : y + dy, x - dx : x + dx] = image[y - dy : y + dy, x - dx : x + dx]
        return pic
    # Anchor side names at window edges, our and opposite names at table center.
    for x, y, dx, dy in (
        (0, 0.254, 0.203, 0.19),
        (w - 0.203 * s, 0.254, 0.203, 0.19),
        (w / 2 - 0.568 * s, 0.651, 0.199, 0.196),
        (w / 2 + 0.346 * s, 0.022, 0.153, 0.181),
    ):
        a, b = round(h / 2 + (y - 0.5) * s), round(x)
        pic[max(a, 0) : a + round(s * dy), max(b, 0) : b + round(s * dx)] = 0
    pic[: round(0.031 * s), round(w / 2 - 0.552 * s) : round(w / 2 + 0.552 * s)] = 0
    _mask_results(pic, h, w, s / 1009)
    return pic


def _mask_results(pic, h, w, scale):
    """Score transfers and the final ranking move names into the middle."""

    def area(x, y, dx, dy):
        a, b = round(w / 2 + (x - 960) * scale), round(h / 2 + (y - 504.5) * scale)
        return pic[max(0, b) : b + round(dy * scale), max(0, a) : a + round(dx * scale)]

    if scale < 0.25:
        return
    blue, green, red = cv2.split(area(977, 231, 413, 69).astype("int16"))
    if ((red - green > 38) & (red - blue > 40) & (red > 115)).mean() > 0.36:
        for x, y in ((806, 153), (928, 364), (1008, 536), (1100, 712)):
            area(x, y, 506, 92)[:] = 0
        return
    centers = ((938, 241), (438, 478), (1375, 478), (938, 721))
    markers = 0
    for x, y in centers:
        blue, green, red = cv2.split(area(x - 104, y - 14, 208, 28).astype("int16"))
        ink = (red < 47) & (blue < 89) & (green < 58) & (blue > red + 11)
        markers += int(ink.mean() > 0.56 and (red > 150).mean() > 0.018)
    if markers >= 3:
        for x, y in centers:
            area(x - 165, y - 31, 330, 64)[:] = 0


def _comparison(before, after, box):
    """Crop one validated hand slot from the two existing, masked client frames."""
    if before.shape != after.shape:
        return None
    h, w = before.shape[:2]
    s = min(h, w * 9 / 16)
    x, y, dx, dy = box
    if not (
        0 <= x < x + dx <= w
        and 0 <= y < y + dy <= h
        and 0.061 * s < dx < 0.106 * s
        and 0.09 * s < dy < 0.157 * s
        and abs(y + dy - (h + s) / 2) < 0.14 * s
    ):
        return None
    return cv2.hconcat([masked(pic)[y : y + dy, x : x + dx] for pic in (before, after)])


class Archive:
    """Rotate only files created by this recorder. No recursive removals."""

    def __init__(self, home, limit):
        self.home, self.limit = home, limit
        self.prefix = datetime.now().strftime("run-%Y%m%d-%H%M%S%f")
        self.part = self.size = 0
        self.pictures = None

    def write(self, row, images):
        if self.pictures is None:
            self.home.mkdir(exist_ok=True, parents=True)
            files = sorted(
                p
                for p in self.home.iterdir()
                if OWN_FILE.fullmatch(p.name) and p.is_file() and not p.is_symlink()
            )
            self.pictures = deque((p, p.stat().st_size) for p in files if p.suffix == ".png")
            self.logs = deque(p for p in files if p.suffix == ".jsonl")
            self.log_size = sum(p.stat().st_size for p in self.logs)
            self.size = self.log_size + sum(n for _, n in self.pictures)
            self.log = None
        if self.log is None or self.log.stat().st_size > min(2**22, self.limit // 4):
            self.part += 1
            self.log = self.home / f"{self.prefix}-{self.part:04d}.jsonl"
            self.log.touch(exist_ok=False)
            self.logs.append(self.log)
        for label, image in images:
            pic = _comparison(*image) if label == "comparison" else masked(image)
            if pic is None:
                continue
            ok, png = cv2.imencode(".png", pic, [cv2.IMWRITE_PNG_COMPRESSION, 1])
            if not ok or len(png) > self.limit // 3:
                continue
            suffix = "-before" if label == "before" else ""
            file = self.log.with_name(f"{self.log.stem}-{row['id']:06d}{suffix}.png")
            with file.open("xb") as out:
                out.write(png)
            self.pictures.append((file, len(png)))
            self.size += len(png)
            row[label] = file.name
        data = (json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n").encode()
        with self.log.open("ab") as out:
            out.write(data)
        self.size += len(data)
        self.log_size += len(data)
        while self.size > self.limit:
            if len(self.logs) > 1 and (not self.pictures or self.log_size > self.limit // 5):
                path = self.logs[0]
                n = path.stat().st_size if path.exists() else 0
                path.unlink(missing_ok=True)
                self.logs.popleft()
                self.log_size -= n
            elif self.pictures:
                path, n = self.pictures[0]
                path.unlink(missing_ok=True)
                self.pictures.popleft()
            else:
                break
            self.size -= n


def issue(result, engine):
    obs, r = result.observation, result.reply
    b = obs.board
    if obs.modal or obs.settlement or obs.layout.choices:
        return "", ""
    if obs.status == "等待发牌":
        return "", obs.status
    if b and b.riichi[0] and not b.actions and not obs.status:
        # The client discards automatically, but an unread opponent meld
        # can still break the replay needed at our next winning prompt.
        melds = [w for w in b.warnings if w.kind == "meld" and w.seat in (1, 2, 3)]
        if melds:
            return "unclear", "、".join(f"{w.kind}:{w.seat}:{w.indices}" for w in melds)
        return "", ""
    if not r.get("ok"):
        return "unread", obs.status or r.get("message", "无建议")
    if b and (b.size == 14 or b.actions) and r.get("action") != "等待":
        if engine != "rules" and r.get("strategy") == "日麻规则":
            return "fallback", r.get("strategyNote") or "改用规则"
    if b and b.warnings:
        return "unclear", "、".join(f"{w.kind}:{w.seat}:{w.indices}" for w in b.warnings)
    return "", ""


class Recorder:
    """The producer only retains immutable frame references; disk I/O is off the GUI."""

    def __init__(self, home=HOME, limit=LIMIT):
        self.store = Archive(home, limit)
        self.queue = Queue(24)
        self.writer = Thread(target=self._run, name="debug-writer", daemon=True)
        self.guard = RLock()
        self.seq = self.dropped = self.errors = self.skipped = 0
        self.enabled = False
        self.counts = Counter()
        self.by_engine = Counter()
        self.engine = None
        self.stalls = Watchdog(ClipStore(home, masked), self._dispatch, self._incident)
        self.writer.start()

    def mode(self, active):
        """A hold does not change the switch. A real transition ends pending readbacks."""
        if not self.enabled or self.automatic == active:
            return
        self.automatic = active
        self.watch = self.last = self.last_frame = None
        self._add("mode", automatic=active)

    def enable(self, on):
        with self.guard:
            self.stalls.reset("切换 Debug")
            self.enabled = on
        self.automatic = None
        self.last_frame = self.last_fault = None
        self.watch = self.sample_stamp = None
        self.identity = None
        self.seen_opening = False
        self.last = self.last_shot = None
        self.last_table = self.last_image = -100
        self.last_warning = None
        if on:
            self.engine = None
            self.counts.clear()
            self.by_engine.clear()
            try:
                version = (
                    (Path(__file__).resolve().parents[1] / "VERSION").read_text("ascii").strip()
                )
            except OSError:
                version = "unknown"
            self._add("start", version=version)
        else:
            self._add(
                "stop",
                counts=dict(self.counts),
                dropped=self.dropped,
                errors=self.errors,
                skipped=self.skipped,
            )

    def trace(self, event, *args):
        # Never hold the lock while writing files or compressing frames.
        with self.guard:
            if self.enabled:
                getattr(self.stalls, event)(*args)

    def _run(self):
        while True:
            try:
                job = self.queue.get(timeout=1.0)
            except Empty:
                try:
                    self.trace("check_capture", time.monotonic())
                except Exception:
                    self.errors += 1
                continue
            try:
                if job is None:
                    return
                if callable(job):
                    job()
                else:
                    self.store.write(*job)
            except Exception:
                self.errors += 1
            finally:
                self.queue.task_done()

    def _dispatch(self, callback, *args):
        # Leave room for control transitions and receipts if the disk is slow.
        if callback == self.stalls.clips.push and self.queue.qsize() >= 4:
            self.skipped += 1
            return
        try:
            self.queue.put_nowait(partial(callback, *args))
        except Full:
            self.dropped += 1

    def _incident(
        self, key, reason, stamp, duration, engine, *, comparison=None, incident=None, frame=None
    ):
        fields = dict(
            type=key,
            reason=reason,
            engine=engine,
            duration=round(duration, 3),
            stamp=round(stamp, 3),
        )
        if key == "priority":
            self._add("priority", incident=incident, frame=frame, **fields)
            return
        if key == "rejected":
            images = (("comparison", comparison),) if comparison is not None else ()
            self._add("rejected", images, stamp=fields["stamp"], engine=engine, reason=reason)
            return
        if key == "gap":
            self._add("gap", **fields)
            return
        fields["clip"] = f"{self.store.prefix}-stall-{self.seq + 1:06d}.html"
        number = self._add("incident", **fields)
        self.counts["incident"] += 1
        return dict(fields, number=number, time=datetime.now().isoformat(timespec="seconds"))

    def _add(self, kind, images=(), **fields):
        with self.guard:
            return self._enqueue(kind, images, fields)

    def _enqueue(self, kind, images, fields):
        self.seq += 1
        row = dict(
            id=self.seq,
            time=datetime.now().isoformat(timespec="milliseconds"),
            kind=kind,
            **fields,
        )
        try:
            self.queue.put_nowait((row, images))
            return self.seq
        except Full:
            self.dropped += 1
            return None

    def fault(self, reason):
        """No stale images or desktop contents for failures outside the table."""
        if self.enabled and self.last_fault != reason:
            self.last_fault = reason
            self.counts["unread"] += 1
            self._add("unread", reason=reason, engine=self.engine)

    def record(
        self,
        engine,
        result,
        stamp,
        frame,
        before=None,
        *,
        continuation=False,
        automatic=False,
        control="",
    ):
        if not self.enabled:
            return
        try:
            self.last_fault = None
            self._observe(
                engine, result, stamp, frame, before, continuation, automatic, control
            )
        except Exception:
            self.errors += 1

    def _observe(self, engine, result, stamp, frame, before, continuation, automatic, control):
        self.engine = engine
        self.sample_stamp = stamp
        obs, r = result.observation, result.reply
        b = obs.board
        category, reason = issue(result, engine)
        if continuation:
            category, reason = "", "执行上一步建议"
        if obs.settlement or obs.modal:
            self.watch = None
            self.last_table = -100
            self.last = None
            self.last_warning = self.last_shot = None
            if obs.settlement:
                self.identity = None
                self.seen_opening = False
            return
        # The rank sheet and the "match ready" screen can retain old tiles
        # behind the overlay. Do not treat those alone as a live table.
        table = b and (
            obs.layout.verified
            or (
                b.round
                and b.seat
                and b.hand_number
                and b.remaining is not None
                and (b.dora or b.points)
            )
        )
        if table:
            self.last_table = stamp
        elif not 0 <= stamp - self.last_table < 2.0:
            return
        if b:
            if b.history and b.seat and b.round and b.hand_number and b.honba is not None:
                identity = (b.round, b.hand_number, b.honba, b.seat)
                if self.identity != identity:
                    self.identity = identity
                    self.seen_opening = False
                    self.last_warning = None
                self.seen_opening |= bool(b.history.opening)
                if category == "fallback" and self.seen_opening and not b.history.opening:
                    reason = "中途丢失起手 · " + reason
        if self.watch:
            start, receipt, previous = self.watch
            if not automatic or stamp - start > 8:
                self.watch = None
            # An occluded tile may look like a winning hand for one frame.
            # A failed analysis is not confirmation that the game advanced.
            elif table and r.get("ok") and not obs.status and not b.warnings:
                signature = self._signature(b)
                if signature != previous:
                    self.watch = None
                elif stamp - start >= 3.0:
                    self.watch = None
                    self.counts["stalled"] += 1
                    images = (
                        (("image", frame),)
                        if frame is not None and self.queue.qsize() < 3
                        else ()
                    )
                    self._add(
                        "stalled",
                        images,
                        engine=engine,
                        receipt=receipt,
                        reason="提交后至少三秒牌面仍未变化",
                        state=b.to_wire(),
                        duration=round(stamp - start, 3),
                    )
        key = (
            engine,
            automatic,
            b,
            category,
            reason,
            r.get("action"),
            r.get("strategy"),
            r.get("tile"),
            r.get("strategyNote"),
            obs.layout.verified,
            control if automatic and b and b.actions else "",
        )
        if key == self.last:
            return
        self.last = key
        images = []
        log = b.history if b else None
        warning = None
        if log:
            warning = (
                bool(log.opening),
                log.ordered,
                sum(e.kind == "discard" and e.tsumogiri is None for e in log.events),
            )
            if (
                not category
                and self.last_warning
                and (
                    warning[0] < self.last_warning[0]
                    or warning[1] < self.last_warning[1]
                    or warning[2] > self.last_warning[2]
                )
            ):
                category, reason = "history", "逐巡记录缺失或新增未知切法"
            self.last_warning = warning
        if category:
            self.counts[category] += 1
            shot = (category, reason, b.actions if b else None)
            if category in ("history", "fallback") and b:
                shot += (b.remaining, b.hand)
            # Don't record a whole lobby, animation or repeated frozen menu.
            gap = 0.22 if category == "fallback" or (b and b.actions) else 1.5
            if (
                shot != self.last_shot
                and (table or (b and b.hand and b.dora and b.round))
                and stamp - self.last_image >= gap
                and frame is not None
                and self.queue.qsize() < 3
            ):
                self.last_image, self.last_shot = stamp, shot
                images.append(("image", frame))
                if (
                    before is not None
                    and self.last_frame is not None
                    and (category != "fallback" or b.warnings or not b.history)
                ):
                    images.append(("before", before))
            else:
                self.skipped += 1
        self.last_frame = self._add(
            category or "frame",
            images,
            engine=engine,
            reason=reason,
            automatic=automatic,
            control=control if automatic else "",
            continuation=continuation,
            state=b.to_wire() if b else None,
            reply=r,
            scores=obs.layout.scores,
            timings=result.timings,
            verified=sorted(obs.layout.verified),
            enabled=obs.layout.enabled,
            stamp=round(stamp, 3),
        )

    @staticmethod
    def _signature(b):
        return (
            b.round,
            b.seat,
            b.hand_number,
            b.honba,
            b.remaining,
            b.hand,
            b.melds,
            b.rivers,
            b.calls,
            b.last,
            tuple(sorted(b.actions)),
        )

    def clicked(self, label, result):
        if not self.enabled:
            return
        if result.observation.settlement:
            self._add("page", engine=self.engine, label=label)
            return
        if label == "补点舍牌":
            self._add(
                "retry",
                engine=self.engine,
                frame=self.last_frame,
                receipt=getattr(self, "receipt", None),
                label=label,
            )
            self.watch = None
            return
        r = result.reply
        # A combination menu or a planned follow-up is execution of the same decision.
        chained = result.continuation or result.selection is not None
        origin = r.get("strategy")
        if not chained and self.engine:
            self.counts["submitted"] += 1
            self.by_engine[self.engine] += 1
            if self.engine in ORIGINS and origin == ORIGINS[self.engine]:
                self.counts[self.engine] += 1
            if self.engine == "mortal" and origin == MORTAL:
                if "切法分歧" in r.get("strategyNote", ""):
                    self.counts["robust"] += 1
                if "抽样" in r.get("strategyNote", ""):
                    self.counts["sampled"] += 1
        receipt = self._add(
            "chain" if chained else "click",
            engine=self.engine,
            label=label,
            frame=getattr(self, "last_frame", None),
            lost_opening=bool(
                self.seen_opening
                and result.observation.board
                and result.observation.board.history
                and not result.observation.board.history.opening
            ),
            reply=r,
        )
        board = result.observation.board
        self.receipt = receipt
        if receipt and board and self.sample_stamp is not None and label != "组合":
            self.watch = (self.sample_stamp, receipt, self._signature(board))

    def summary(self, engine=None):
        c = self.counts
        engine = engine or self.engine
        n, m = self.by_engine[engine], c[engine]
        label = ORIGINS.get(engine, engine or "本次").split()[0]
        rate = f"{m}/{n} · {100*m/n:.1f}%" if n else "暂无提交"
        if engine not in ORIGINS:
            rate = f"提交 {n}"
        bad = f" · 异常 {self.errors+self.dropped}" if self.errors + self.dropped else ""
        clips = f"  ·  回放 {c['incident']}" if c["incident"] else ""
        return f"{label} {rate}  ·  待读 {c['unread']+c['unclear']}{clips}{bad}"

    def close(self):
        if self.enabled:
            self.enable(False)
        self.queue.put(None)
        self.writer.join()
