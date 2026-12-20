"""Read a trusted local command from engines.json. Connect over UTF-8 JSON Lines."""

from __future__ import annotations

import json
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from core.contracts import PROTOCOL_VERSION, Board, Reply
from core.lines import LineProcess

ROOT = Path(__file__).resolve().parents[1]
PREFERENCE = ROOT.parent / "local" / "engine.local.json"


def menu_configs(path=ROOT / "engines.json"):
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    options = {}
    for name in data["engines"]:
        try:
            options[name] = load_config(name, path)
        except ValueError:
            continue
    return options


def saved_engine(path=PREFERENCE):
    try:
        key = json.loads(path.read_text("utf-8"))["active"]
        return key if isinstance(key, str) and key != "akagi" else None
    except (OSError, TypeError, ValueError, KeyError):
        return None


def remember_engine(key, path=PREFERENCE):
    """Persist only the key. Never write executable paths, game data or F8 mode."""
    if key == "akagi":
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"active": key}), encoding="utf8")
    tmp.replace(path)


def _executable(value: str, root: Path) -> str:
    if value == "{node}":
        candidates = [
            shutil.which("node"),
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "nodejs" / "node.exe",
        ]
    elif value == "{python}":
        python = Path(sys.executable)
        candidates = [
            python.with_name("python.exe") if python.name.lower() == "pythonw.exe" else python
        ]
    else:
        candidates = [root / value, shutil.which(value)]
    for item in candidates:
        if item and Path(item).is_file():
            return str(Path(item).resolve())
    raise ValueError("找不到决策引擎程序，请检查 engines.json 和运行环境。")


@dataclass(frozen=True)
class EngineConfig:
    key: str
    label: str
    command: tuple[str, ...]
    timeout: float
    root: Path
    warmup: float = 0.0


def load_config(key: str | None = None, path: Path = ROOT / "engines.json") -> EngineConfig:
    """A CLI key overrides the file for this run only. No implicit fallback."""
    try:
        root = path.resolve().parent
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        selected = key if key is not None else data["active"]
        item = data["engines"][selected]
        label = item["label"]
        args = item["command"]
        ms = item.get("timeoutMs", 700)
        warm = item.get("warmupMs", 0)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise ValueError("无法读取引擎配置，请检查 engines.json 中的 active 与 engines。") from exc
    if (
        not isinstance(label, str)
        or not label.strip()
        or len(label) > 24
        or not label.isprintable()
        or not isinstance(args, list)
        or not args
        or not all(isinstance(s, str) and s for s in args)
        or type(ms) is not int
        or not 50 <= ms <= 1000
        or type(warm) is not int
        or not 0 <= warm <= 15000
    ):
        raise ValueError("引擎配置无效，请核对名称、命令参数和超时时间。")
    return EngineConfig(
        selected, label, (_executable(args[0], root), *args[1:]), ms / 1000, root, warm / 1000
    )


class JsonEngine:
    """One live process per engine. Match every response to its originating frame."""

    def __init__(self, config: EngineConfig):
        self.config = config
        self.transport = LineProcess(list(config.command), cwd=config.root)
        self.sequence = 0

    def prepare(self):
        if not self.config.warmup:
            return
        child = self.transport.proc
        if child is not None and child.poll() is None:
            return
        result = self.transport.send(b'{"version":1,"id":0,"warmup":true}', self.config.warmup)
        if (
            result != {"version": 1, "id": 0, "ready": True}
            or type(result["version"]) is not int
            or type(result["id"]) is not int
            or result["ready"] is not True
        ):
            self.transport.stop(abort=True)
            raise ValueError("决策引擎未就绪，请检查模型安装。")

    def decide(self, board: Board) -> Reply:
        self.prepare()
        self.sequence += 1
        request = {"version": PROTOCOL_VERSION, "id": self.sequence, "state": board.to_wire()}
        payload = json.dumps(
            request, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        ).encode("utf8")
        if len(payload) > 32768:
            raise ValueError("牌面记录过长")
        response = self.transport.send(payload, self.config.timeout)
        if (
            type(response.get("version")) is not int
            or response["version"] != PROTOCOL_VERSION
            or type(response.get("id")) is not int
            or response["id"] != self.sequence
            or not isinstance(response.get("advice"), dict)
        ):
            self.transport.stop(abort=True)
            raise ValueError("引擎版本、编号或返回格式不符")
        return response["advice"]

    def close(self):
        self.transport.stop()
