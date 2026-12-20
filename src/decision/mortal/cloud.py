"""Optional Akagi MJAPI v3. The worker only contacts a fixed HTTPS origin."""

from collections import OrderedDict
from concurrent.futures import Future, InvalidStateError
from dataclasses import dataclass, field
import http.client
import json
from pathlib import Path
import re
import threading
import time

from core.mjai import Incomplete
from .policy import Unavailable, plan, predict

HOST = "mjapi.shinkuan.me"
FILE = Path(__file__).resolve().parents[3] / "local" / "akagi.dpapi"
MODEL = re.compile(r"[A-Za-z0-9_.-]{1,64}")
LIMIT = 64 * 1024
DEADLINE = 1.8


@dataclass(frozen=True)
class Account:
    key: str = field(repr=False)
    model: str = ""

    def __post_init__(self):
        if not (isinstance(self.key, str) and re.fullmatch(r"[!-~]{1,512}", self.key)):
            raise ValueError("请填写有效的 API Key")
        if not isinstance(self.model, str) or (self.model and not MODEL.fullmatch(self.model)):
            raise ValueError("请核对模型 ID")

    def save(self, path=FILE):
        import win32crypt

        private = json.dumps([self.key, self.model]).encode("ascii")
        data = win32crypt.CryptProtectData(private, "majsoul_assit", None, None, None, 1)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(data)
        tmp.replace(path)

    @classmethod
    def read(cls, path=FILE):
        import win32crypt

        try:
            enc = path.read_bytes()
            if len(enc) > 8192:
                raise ValueError()
            private = win32crypt.CryptUnprotectData(enc, None, None, None, 1)[1]
            key, model = json.loads(private)
            return cls(key, model)
        except Exception:
            raise ValueError("请先运行「配置云端.cmd」") from None


def request(account, payload=None, timeout=4):
    # http.client does not follow redirects. Never include a response body,
    # authorization header or an exception from the transport in diagnostics.
    conn = http.client.HTTPSConnection(HOST, timeout=timeout)
    headers = {
        "Authorization": "Bearer " + account.key,
        "Content-Type": "application/json",
        "User-Agent": "majsoul_assit/0.9",
    }
    try:
        if payload is None:
            conn.request("GET", "/v3/models", headers=headers)
        else:
            raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode()
            conn.request("POST", "/v3/react", body=raw, headers=headers)
        res = conn.getresponse()
        if res.status in (401, 403):
            raise Unavailable("云端密钥或权限待核")
        if res.status == 429:
            raise Unavailable("云端请求受限")
        if res.status != 200:
            raise Unavailable("云端服务暂不可用")
        data = res.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise Unavailable("云端响应过长")
        reply = json.loads(data.decode("utf8"))
        if not isinstance(reply, dict):
            raise Unavailable("云端响应待核")
        return reply
    except Unavailable:
        raise
    except TimeoutError:
        raise Unavailable("云端超时") from None
    except Exception:
        raise Unavailable("云端连接或响应异常") from None
    finally:
        conn.close()


def models(account):
    items = request(account).get("models")
    if not isinstance(items, list):
        raise Unavailable("云端模型列表待核")
    return [
        m["id"]
        for m in items
        if isinstance(m, dict)
        and m.get("game") == "4p"
        and isinstance(m.get("id"), str)
        and MODEL.fullmatch(m["id"])
    ]


class RemoteBot:
    label = "Akagi 云端"
    compare = False

    def __init__(self, account, *, send=request, clock=time.monotonic):
        self.account = account
        self.send = send
        self.clock = clock
        self.active = None
        self.cache = OrderedDict()
        self.replies = OrderedDict()
        self.cooldown = 0
        self.denied = False

    def _once(self, player, events, deadline):
        key = (player, json.dumps(events, separators=(",", ":")))
        if key in self.replies:
            return self.replies[key]
        payload = dict(player_id=player, events=events)
        if self.account.model:
            payload["model"] = self.account.model
        left = deadline - self.clock()
        if left <= 0:
            raise Unavailable("云端超时")
        reply = self.send(self.account, payload, timeout=left)
        if self.clock() >= deadline:
            raise Unavailable("云端超时")
        model = reply.get("model")
        if model is not None and (
            not isinstance(model, str)
            or not MODEL.fullmatch(model)
            or (self.account.model and self.account.model != model)
        ):
            raise Unavailable("云端模型标识不符")
        reaction = reply.get("reaction")
        if not isinstance(reaction, dict):
            raise Unavailable("云端未返回动作")
        # A button can close without a new draw. Revalidate the raw move
        # against the new buttons locally without billing that prefix twice.
        self.replies[key] = reaction
        if len(self.replies) > 8:
            self.replies.popitem(last=False)
        return reaction

    def _run(self, future, board, checked, deadline):
        class Exchange:
            label = RemoteBot.label

            def react(_, player, events):
                if future.cancelled():
                    raise Unavailable("牌面已更新")
                return self._once(player, events, deadline)

        try:
            result = predict(Exchange(), board, checked)
        except Unavailable as exc:
            result = {"delegate": str(exc)}
        except Exception:
            result = {"delegate": "云端响应待核"}
        if not future.cancelled():
            try:
                future.set_result(result)
            except InvalidStateError:
                pass

    def remember(self, signature, result):
        self.cache[signature] = result
        if len(self.cache) > 8:
            self.cache.popitem(last=False)
        if result.get("delegate") == "云端密钥或权限待核":
            self.denied = True
        elif result.get("delegate") == "云端请求受限":
            self.cooldown = self.clock() + 60
        elif result.get("delegate", "").startswith("云端"):
            self.cooldown = self.clock() + 5
        return result

    def proposal(self, board):
        # Poll between captures. An in-flight request never blocks recognition,
        # and cannot grant a click until validated against a fresh frame.
        try:
            checked = plan(board)
        except (Incomplete, Unavailable) as exc:
            return {"delegate": str(exc)}
        trace = checked.traces[0]
        signature = (
            trace.player_id,
            json.dumps(trace.events, separators=(",", ":")),
            board.hand,
            tuple(sorted(board.actions)),
            board.last,
        )
        if self.active:
            old, future, deadline, thread = self.active
            if future.done() and not future.cancelled() and self.clock() < deadline:
                self.remember(old, future.result())
                self.active = None
            elif self.clock() >= deadline or old != signature or future.cancelled():
                future.cancel()
                if old not in self.cache:
                    self.remember(
                        old, {"delegate": "云端超时" if old == signature else "云端牌面已更新"}
                    )
                if not thread.is_alive():
                    self.active = None
                else:
                    return {"delegate": "云端请求已过期"}
            else:
                return None
        if signature in self.cache:
            return self.cache[signature]
        if self.denied:
            return {"delegate": "云端密钥或权限待核"}
        if self.clock() < self.cooldown:
            return {"delegate": "云端冷却中"}
        future = Future()
        deadline = self.clock() + DEADLINE
        thread = threading.Thread(
            target=self._run, args=(future, board, checked, deadline), daemon=True
        )
        self.active = (signature, future, deadline, thread)
        thread.start()
        return None

    def close(self):
        if self.active:
            self.active[1].cancel()
