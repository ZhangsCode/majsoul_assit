"""Compose recognition and a decision engine. Contains no Qt or Windows code."""

from time import perf_counter

from .contracts import Analysis, DecisionEngine, Observation, Recognizer
from .validation import normalize_reply, validate_observation


def unavailable(obs: Observation, message: str, timings=None) -> Analysis:
    return Analysis(obs, {"ok": False, "message": message}, timings=timings)


class Pipeline:
    def __init__(self, reader: Recognizer, engine: DecisionEngine):
        self.reader = reader
        self.engine = engine

    def replace_engine(self, new_engine: DecisionEngine):
        """Run on the same worker queue as process. Keep the old backend on failure."""
        try:
            prepare = getattr(new_engine, "prepare", None)
            if prepare:
                prepare()
        except Exception:
            new_engine.close()
            raise
        previous, self.engine = self.engine, new_engine
        previous.close()

    def process(self, frame, stamp: float) -> Analysis:
        return self.process_clip(frame, stamp, ())

    def process_clip(self, frame, stamp: float, history) -> Analysis:
        """A clip supplies optical evidence only. One call produces one observation."""
        start = perf_counter()
        decision = None

        def elapsed():
            end = perf_counter()
            if decision is None:
                return round(1000 * (end - start)), None
            return round(1000 * (decision - start)), round(1000 * (end - decision))

        try:
            read_clip = getattr(self.reader, "read_clip", None)
            if history and read_clip:
                obs = read_clip(frame, stamp, history)
            else:
                obs = self.reader.read(frame, stamp)
            if obs.modal or obs.settlement or obs.status or obs.board is None:
                return unavailable(obs, obs.status or "等待清晰牌桌", elapsed())
            validate_observation(obs, frame.shape[1], frame.shape[0])
        except Exception as exc:
            self.reset()
            return unavailable(Observation(), "识别异常 · " + type(exc).__name__, elapsed())
        decision = perf_counter()
        try:
            reply = self.engine.decide(obs.board)
            return Analysis(obs, normalize_reply(obs.board, reply), timings=elapsed())
        except TimeoutError:
            return unavailable(obs, "决策超时，下一帧重试", elapsed())
        except (ValueError, KeyError, TypeError, IndexError):
            return unavailable(obs, "引擎结果与当前牌面不符", elapsed())
        except Exception as exc:
            return unavailable(obs, "决策异常 · " + type(exc).__name__, elapsed())

    def reset(self):
        self.reader.reset()

    def interrupt(self):
        # Drop click evidence immediately. The journal can resume only if the
        # fresh scoreboard identity, counters and river prefixes still agree.
        getattr(self.reader, "interrupt", self.reader.reset)()

    def close(self):
        try:
            self.reader.close()
        finally:
            self.engine.close()
