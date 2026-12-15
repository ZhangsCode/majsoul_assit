"""Private Python worker. Communicates only over local pipes. No game access."""

import json
import os
import sys
from pathlib import Path

os.environ.update(OPENBLAS_NUM_THREADS="1", MKL_NUM_THREADS="1", OMP_NUM_THREADS="1")
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from core.lines import LineProcess
from decision.engine import ROOT, _executable
from decision.jianyang import installed


def serve():
    strategy = None
    error = "未安装 JianYangAI，请运行本地模型安装工具"
    if installed():
        try:
            from decision.jianyang.policy import Strategy
            from decision.jianyang.snapshot import board_from_state

            strategy = Strategy()
        except (OSError, ValueError, ImportError, KeyError):
            error = "JianYangAI 文件或运行环境异常，请检查安装"
    coach = LineProcess(
        [_executable("{node}", ROOT), "decision/worker.js", "jianyang-detail"], cwd=ROOT
    )
    previous = answer = None
    try:
        for line in sys.stdin.buffer:
            seq = None
            try:
                request = json.loads(line.decode("utf8"))
                seq = request["id"]
                if seq == 0 and request.get("warmup") is True and request.get("version") == 1:
                    ready = bool(strategy) and coach.send(line.strip(), 3).get("ready") is True
                    status = {"version": 1, "id": 0, "ready": ready}
                    if not ready:
                        status["message"] = error
                    sys.stdout.buffer.write(json.dumps(status).encode() + b"\n")
                    sys.stdout.buffer.flush()
                    continue
                if request["version"] != 1 or type(seq) is not int or seq < 1:
                    raise ValueError("protocol")
                state = request["state"]
                if not strategy:
                    advice = {"ok": False, "message": error}
                elif state == previous and answer is not None:
                    advice = answer
                else:
                    board = board_from_state(state)
                    proposal = strategy.propose(board)
                    payload = {"id": seq, "version": 1, "state": state, "proposal": proposal}
                    encoded = json.dumps(
                        payload, ensure_ascii=False, separators=(",", ":")
                    ).encode()
                    result = coach.send(encoded, 0.65)
                    if result.get("id") != seq or result.get("version") != 1:
                        raise ValueError("stale")
                    advice = result["advice"]
                    if advice.get("ok"):
                        previous, answer = state, advice
            except Exception:
                advice = {"ok": False, "message": "JianYangAI 本帧未完成，等待复核"}
            reply = json.dumps({"version": 1, "id": seq, "advice": advice}, ensure_ascii=False)
            sys.stdout.buffer.write(reply.encode() + b"\n")
            sys.stdout.buffer.flush()
    finally:
        coach.stop()


if __name__ == "__main__":
    serve()
