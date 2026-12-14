"""Minimal third-party engine adapter, using the Python standard library.

Change decide() to call a trusted local model. By default this example reports
connection status only. It never recommends a placeholder discard.
"""

import json
import sys


def decide(state):
    # state["hand"] is in screen order. See 开发文档.md for the response fields.
    return {"ok": False, "message": "示例引擎已连接，尚未设置策略"}


def serve():
    for line in sys.stdin.buffer:
        request_id = None
        try:
            request = json.loads(line.decode("utf-8"))
            request_id = request["id"]
            if request["version"] != 1:
                raise ValueError("version")
            answer = decide(request["state"])
        except Exception:
            answer = {"ok": False, "message": "示例引擎无法处理此帧"}
        envelope = {"version": 1, "id": request_id, "advice": answer}
        encoded = json.dumps(envelope, ensure_ascii=False, allow_nan=False)
        sys.stdout.buffer.write(encoded.encode("utf-8") + b"\n")
        sys.stdout.buffer.flush()


if __name__ == "__main__":
    serve()
