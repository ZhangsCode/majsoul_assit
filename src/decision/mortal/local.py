"""In-process inference inside the dedicated, offline JSON Lines worker only."""

import importlib.util
import json
import os
import sys

from . import HOME, supported, verify


def _load(name):
    spec = importlib.util.spec_from_file_location(name, HOME / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class LocalBot:
    label = "Mortal 本地"
    compare = True
    local = True

    def __init__(self):
        if not supported():
            raise RuntimeError("需要 Windows x64 和 Python 3.12")
        verify()
        os.environ.pop("AKAGI_BOT_CONFIG", None)
        import torch

        torch.set_num_threads(1)
        if tuple(map(int, torch.__version__.split(".")[:2])) < (2, 6):
            raise RuntimeError("请安装 PyTorch 2.6 或更新版本")
        _load("_libriichi_loader")
        _load("online_status")
        model = _load("model")
        model.ot_settings = {"online": False}
        device = torch.device("cpu")
        checkpoint = torch.load(HOME / "mortal.pth", map_location=device, weights_only=True)
        cfg = checkpoint["config"]
        v = cfg["control"]["version"]
        brain = model.Brain(version=v, **cfg["resnet"])
        head = model.DQN(version=v)
        brain.load_state_dict(checkpoint["mortal"])
        head.load_state_dict(checkpoint["current_dqn"])
        self.engine = model.MortalEngine(
            brain.eval(),
            head.eval(),
            is_oracle=False,
            version=v,
            device=device,
            enable_amp=False,
            enable_quick_eval=False,
            enable_rule_based_agari_guard=True,
            name="mortal",
        )
        self.bot = model.Bot

    def react(self, player, events):
        # Never carry state across screenshots. Prior actions replay without inference.
        bot = self.bot(self.engine, player)
        for event in events[:-1]:
            bot.react(json.dumps(event, separators=(",", ":")), can_act=False)
        raw = bot.react(json.dumps(events[-1], separators=(",", ":")), can_act=True)
        return json.loads(raw) if raw else None

    def smoke(self):
        from core.mjai import tile
        from core.contracts import unpack

        hand = list(map(tile, unpack("123m456p789s45m11z")))
        events = [
            dict(type="start_game"),
            dict(
                type="start_kyoku",
                bakaze="E",
                dora_marker="N",
                kyoku=1,
                honba=0,
                kyotaku=0,
                oya=0,
                scores=[25000] * 4,
                tehais=[hand] + [["?"] * 13 for _ in range(3)],
            ),
            dict(type="tsumo", actor=0, pai="1p"),
        ]
        result = self.react(0, events)
        if not result or result.get("actor") != 0 or result["type"] not in ("reach", "dahai"):
            raise RuntimeError("模型未给出合法的摸牌响应")
        return result["type"]
