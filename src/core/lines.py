"""Small single-flight transport shared by local OCR and decision processes."""

import json
import os
import queue
import subprocess
import threading
from pathlib import Path

MAX_REPLY = 65536


class LineProcess:
    """A dedicated I/O thread bounds both pipe writes and reads.

    One caller at a time. After a timeout, discard both pipes and their queues,
    so a late line cannot be consumed by a subsequent request.
    """

    def __init__(self, args: list[str], *, cwd: Path):
        self.args = args
        self.cwd = cwd
        self.proc = None
        self.thread = None

    @staticmethod
    def _exchange(proc, requests, replies):
        try:
            with proc.stdin, proc.stdout:
                while (payload := requests.get()) is not None:
                    proc.stdin.write(payload + b"\n")
                    proc.stdin.flush()
                    line = proc.stdout.readline(MAX_REPLY + 1)
                    if len(line) > MAX_REPLY or not line.endswith(b"\n"):
                        raise ValueError("本地组件返回的记录不完整或过长")
                    replies.put(line)
        except (ValueError, OSError) as exc:
            replies.put(exc)

    def _start(self):
        env = dict(os.environ)
        env.pop("NODE_OPTIONS", None)
        self.proc = subprocess.Popen(
            self.args,
            cwd=self.cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        self.requests = queue.SimpleQueue()
        self.replies = queue.SimpleQueue()
        self.thread = threading.Thread(
            target=self._exchange, args=(self.proc, self.requests, self.replies), daemon=True
        )
        self.thread.start()

    def send(self, payload: bytes, timeout: float = 0.5) -> dict:
        if b"\n" in payload or b"\r" in payload:
            raise ValueError("本地组件只接收单行数据")
        if self.proc is None or self.proc.poll() is not None:
            self.stop()
            self._start()
        try:
            self.requests.put(payload)
            try:
                line = self.replies.get(timeout=timeout)
            except queue.Empty as exc:
                raise TimeoutError("本地组件超时") from exc
            if isinstance(line, Exception):
                raise line
            result = json.loads(line.decode("utf-8-sig"))
            if not isinstance(result, dict):
                raise ValueError("本地组件应返回 JSON 对象")
            return result
        except Exception:
            self.stop(abort=True)
            raise

    def stop(self, *, abort: bool = False) -> None:
        proc, self.proc = self.proc, None
        if proc is None:
            return
        self.requests.put(None)
        if abort and proc.poll() is None:
            proc.terminate()
        try:
            proc.wait(timeout=0.25)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=1)
        self.thread.join(timeout=0.25)
        self.thread = None
