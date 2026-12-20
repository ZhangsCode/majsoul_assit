"""One persistent model and local rules coach per selected MJAI backend."""

import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.lines import LineProcess
from core.validation import normalize_reply
from core.wire import board_from_state
from decision.engine import ROOT, _executable
from decision.mortal.policy import propose


def encode(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode(
        "utf8"
    )


class Worker:
    def __init__(self, backend):
        self.backend = backend
        self.previous = self.answer = None
        self.coach = LineProcess(
            [_executable("{node}", ROOT), "decision/worker.js", "mjai-detail"], cwd=ROOT
        )

    def ready(self):
        payload = encode(dict(version=1, id=0, warmup=True))
        return self.coach.send(payload, 3) == dict(version=1, id=0, ready=True)

    def decide(self, request):
        state = request["state"]
        seq = request["id"]
        if self.previous == state:
            return self.answer
        board = board_from_state(state)
        if board.size == 13 and not board.actions:
            # No neural action is due. Provide only local waiting metrics.
            proposal = {
                "waiting": True,
                "strategy": self.backend.label,
                "strategyNote": "等待操作",
            }
        elif hasattr(self.backend, "proposal"):
            proposal = self.backend.proposal(board)
            if proposal is None:
                self.previous = self.answer = None
                return {"ok": False, "message": "等待云端决策 · 复核当前画面"}
        else:
            proposal = propose(self.backend, board)
        payload = encode(dict(version=1, id=seq, state=state, proposal=proposal))
        result = self.coach.send(payload, 0.58)
        if result.get("version") != 1 or result.get("id") != seq:
            raise ValueError("stale")
        advice = normalize_reply(board, result["advice"])
        self.previous, self.answer = state, advice
        return advice

    def close(self):
        if hasattr(self.backend, "close"):
            self.backend.close()
        self.coach.stop()


def load_backend(mode):
    if mode == "cloud":
        from decision.mortal.cloud import Account, RemoteBot

        return RemoteBot(Account.read())
    if mode == "local":
        from decision.mortal.local import LocalBot

        bot = LocalBot()
        bot.smoke()
        return bot
    raise ValueError("unknown backend")


def serve(mode):
    worker = None
    try:
        for line in sys.stdin.buffer:
            seq = None
            try:
                request = json.loads(line)
                seq = request["id"]
                if request["version"] != 1 or type(seq) is not int or seq < 0:
                    raise ValueError("protocol")
                if seq == 0 and request.get("warmup") is True and worker is None:
                    worker = Worker(load_backend(mode))
                    result = dict(version=1, id=0, ready=worker.ready())
                elif seq > 0 and worker is not None:
                    result = dict(version=1, id=seq, advice=worker.decide(request))
                else:
                    raise ValueError("warmup")
            except Exception:
                result = dict(
                    version=1,
                    id=seq,
                    advice=dict(ok=False, message="引擎未就绪，请核对安装或配置"),
                )
            sys.stdout.buffer.write(encode(result) + b"\n")
            sys.stdout.buffer.flush()
    finally:
        if worker:
            worker.close()


if __name__ == "__main__":
    os.environ.update(OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
    serve(sys.argv[1])
