"""Akagi v3 wire tests with fake credentials and a local transport double."""

import json
from dataclasses import replace
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from decision.mortal.cloud import Account, RemoteBot, HOST, LIMIT, DEADLINE, models, request
from decision.mortal.policy import Unavailable
from decision.mortal.worker import Worker
from test_mortal import CHI, draw, incoming, discard


class TestService(unittest.TestCase):
    def setUp(self):
        self.account = Account("placeholder-not-a-key", "4p-demo")
        self.clock = 0.0
        self.requests = []

    def transport(self, *reactions):
        items = iter(reactions)

        def send(account, payload, timeout):
            self.requests.append(payload)
            self.assertIs(account, self.account)
            self.assertGreater(timeout, 0)
            return dict(reaction=next(items), model="4p-demo", candidates=[])

        return RemoteBot(self.account, send=send, clock=lambda: self.clock)

    def finish(self, bot, b):
        bot.active[-1].join(2)
        return bot.proposal(b)

    def test_dpapi_round_trip_no_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "config.dpapi"
            self.account.save(file)
            self.assertNotIn(self.account.key.encode(), file.read_bytes())
            self.assertNotIn(self.account.key, repr(self.account))
            self.assertEqual(Account.read(file), self.account)
            file.write_bytes(b"invalid")
            with self.assertRaises(ValueError):
                Account.read(file)
        for key, model in [
            ("", ""),
            ("abc\r\n", ""),
            ("abc", "model/../"),
            ("a", "x" * 100),
        ]:
            with self.assertRaises(ValueError):
                Account(key, model)

    @patch("decision.mortal.cloud.http.client.HTTPSConnection")
    def test_https_auth_and_4p_models(self, connection):
        con = connection.return_value
        res = con.getresponse.return_value
        res.status = 200
        res.read.return_value = (
            b'{"models":[{"id":"4p-x","game":"4p"},{"id":"3p-y","game":"3p"}]}'
        )
        self.assertEqual(models(self.account), ["4p-x"])
        self.assertEqual(con.request.call_args.args, ("GET", "/v3/models"))
        res.read.return_value = b'{"reaction":{"type":"none"}}'
        request(self.account, dict(player_id=1, events=[]))
        connection.assert_called_with(HOST, timeout=4)
        args = con.request.call_args
        self.assertEqual(args.args, ("POST", "/v3/react"))
        self.assertEqual(args.kwargs["headers"]["Authorization"], "Bearer " + self.account.key)
        self.assertNotIn(self.account.key.encode(), args.kwargs["body"])
        self.assertEqual(json.loads(args.kwargs["body"]), dict(player_id=1, events=[]))
        self.assertEqual(con.close.call_count, 2)

    @patch("decision.mortal.cloud.http.client.HTTPSConnection")
    def test_no_redirect_no_server_error_text(self, connection):
        con = connection.return_value
        res = con.getresponse.return_value
        for status, body in [
            (301, b""),
            (401, b""),
            (403, b""),
            (429, b""),
            (500, b""),
            (200, b"x" * (LIMIT + 1)),
            (200, self.account.key.encode()),
            (200, b"[]"),
        ]:
            res.status, status0 = status, con.request.call_count
            res.read.return_value = body
            with self.assertRaises(Unavailable) as cm:
                request(self.account, {})
            self.assertNotIn(self.account.key, str(cm.exception))
            self.assertEqual(con.request.call_count, status0 + 1)
        con.request.side_effect = TimeoutError()
        with self.assertRaisesRegex(Unavailable, "超时"):
            request(self.account, {})

    def test_missing_or_hypothetical_input_never_sent(self):
        bot = self.transport()
        for b in [
            incoming(cut=None),
            replace(draw(), history=None),
            draw(actions=("立直",)),
            replace(draw(), points=None),
            incoming(buttons=()),
            draw(actions=("自摸",)),
        ]:
            self.assertIn("delegate", bot.proposal(b))
        self.assertFalse(self.requests)

    def test_complete_call_two_step_and_duplicate(self):
        bot = self.transport({**CHI, "meta": {"unsafe": "ignore"}}, discard("7s", actor=1))
        b = incoming()
        self.assertIsNone(bot.proposal(b))
        self.assertEqual(self.finish(bot, b)["choice"]["followTile"], "7s")
        self.assertEqual(bot.proposal(b)["choice"]["action"], "吃")
        self.assertEqual(len(self.requests), 2)
        q, p = self.requests
        self.assertEqual(set(q), {"player_id", "events", "model"})
        self.assertEqual(q["player_id"], 1)
        self.assertEqual(q["events"][0], dict(type="start_game"))
        self.assertEqual(q["events"][1]["tehais"][0], ["?"] * 13)
        self.assertEqual(p["events"], q["events"] + (CHI,))

    def test_reach_echo_and_button_change_no_duplicate_payment(self):
        bot = self.transport(dict(type="reach", actor=0), discard("1p", True))
        b = draw(actions=("立直", "过"))
        self.assertIsNone(bot.proposal(b))
        self.assertEqual(self.finish(bot, b)["choice"]["action"], "立直")
        self.assertEqual(self.requests[-1]["events"][-1], dict(type="reach", actor=0))
        self.assertIsNone(bot.proposal(draw()))
        self.assertIn("delegate", self.finish(bot, draw()))
        self.assertEqual(len(self.requests), 2)

    def test_worker_poll_fresh_frame_and_wrong_seat_fallback(self):
        for actor, source in [(0, "Akagi 云端"), (2, "日麻规则")]:
            bot = self.transport(discard("1p", True, actor))
            worker = Worker(bot)
            self.addCleanup(worker.close)
            worker.ready()
            payload = dict(id=1, state=draw().to_wire())
            self.assertFalse(worker.decide(payload)["ok"])
            bot.active[-1].join(2)
            r = worker.decide(dict(payload, id=2))
            self.assertEqual(r["strategy"], source)
            self.assertEqual(worker.decide(dict(payload, id=3)), r)

    def test_late_and_inflight_responses_never_used(self):
        b = draw()
        bot = self.transport(discard("1p", True))
        self.assertIsNone(bot.proposal(b))
        bot.active[-1].join(2)
        self.clock += DEADLINE + 1
        self.assertIn("超时", bot.proposal(b)["delegate"])
        self.assertIn("超时", bot.proposal(b)["delegate"])
        gate = threading.Event()
        self.addCleanup(gate.set)

        def send(*args, **kwargs):
            gate.wait(2)
            return dict(reaction=discard("1p", True))

        other = RemoteBot(self.account, send=send)
        self.assertIsNone(other.proposal(b))
        self.assertIsNone(other.proposal(b))
        self.assertIn("delegate", other.proposal(draw(tile="2p")))
        gate.set()
        other.active[-1].join(2)
        self.assertIn("delegate", other.proposal(b))

    def test_rejection_rate_limit_and_model_mismatch(self):
        for text in ("云端密钥或权限待核", "云端请求受限", "云端模型标识不符"):

            def fail(*args, **kwargs):
                self.requests.append(1)
                if "模型" in text:
                    return dict(model="3p-no", reaction=discard("1p", True))
                raise Unavailable(text)

            self.requests.clear()
            bot = RemoteBot(self.account, send=fail)
            self.assertIsNone(bot.proposal(draw()))
            self.assertEqual(self.finish(bot, draw())["delegate"], text)
            self.assertIn("delegate", bot.proposal(draw(tile="2p")))
            self.assertEqual(len(self.requests), 1)
