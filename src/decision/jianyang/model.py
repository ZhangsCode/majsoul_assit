"""Local inference for the 228 opponent wait classifiers, without loading pickles."""

import hashlib
import sys
import time
from functools import lru_cache
from types import ModuleType

import numpy as np

from . import FAMILIES, HOME, MANIFEST, width


class SearchLimit(Exception):
    """The worker still has time to ask the local rules about this board."""


class SuitPartitions:
    """Memoize the installed policy's pure one-suit function, never a decision."""

    def __init__(self, partition):
        self.cached = lru_cache(maxsize=768)(lambda key: partition(list(key)))
        self.deadline = None

    def __call__(self, tiles):
        # The original function recurses through its own static method, so
        # even an unusually expensive first search checks its budget often.
        if self.deadline is not None and time.perf_counter() >= self.deadline:
            raise SearchLimit
        shapes = self.cached(tuple(tiles))
        # The caller works with mutable lists. Do not share them across turns
        # or let a downstream mutation contaminate the recursive cache.
        return [[group[:] for group in shape] for shape in shapes]


# Import only the audited strategy modules, in dependency order. The upstream
# network client, legacy diagnostics and pickle loader are never invoked.
MODULES = (
    "client.mahjong_tile",
    "client.mahjong_meld",
    "client.mahjong_player",
    "client.mahjong_table",
    "agents.ai_interface",
    "agents.utils.win_calc",
    "agents.utils.wait_calc",
    "agents.jianyang_ai",
)


def load_strategy(home=HOME):
    analyzer = ModuleType("analysis.analyzer")
    analyzer.LogTrace = lambda f: f
    sys.modules[analyzer.__name__] = analyzer
    for name in MODULES:
        path = name.replace(".", "/") + ".py"
        source = (home / path).read_bytes()
        if hashlib.sha256(source).hexdigest() != MANIFEST["sha256"][path]:
            raise ValueError("JianYangAI 源文件未通过校验")
        module = ModuleType(name)
        module.__file__ = str(home / path)
        sys.modules[name] = module
        exec(compile(source, module.__file__, "exec"), module.__dict__)
    return sys.modules["agents.jianyang_ai"], sys.modules["client.mahjong_table"].GameTable


def load_family(key, home):
    count, layers = FAMILIES[key]
    raw = (home / (key + ".bin")).read_bytes()
    if hashlib.sha256(raw).hexdigest() != MANIFEST["arrays"][key]:
        raise ValueError("JianYangAI 参数未通过校验")
    bank = np.frombuffer(raw, "<f8").reshape(count, width(layers))
    offset = 0
    blocks = []
    for x, y in zip(layers, layers[1:]):
        end = offset + x * y
        blocks.append((bank[:, offset:end].reshape(count, x, y), bank[:, end : end + y]))
        offset = end + y
    return tuple(blocks)


def logits(blocks, features):
    """Batched ReLU MLP. Logistic probability > 0.5 iff the final logit is positive."""
    x = features
    for i, (w, bias) in enumerate(blocks):
        if i == 0:
            x = np.matmul(x, w)
        else:
            x = np.matmul(x[:, None, :], w)[:, 0, :]
        x += bias
        if i < len(blocks) - 1:
            np.maximum(x, 0, out=x)
    return x


class Ensemble:
    def __init__(self, home=HOME):
        self.banks = {name: load_family(name, home) for name in FAMILIES}
        self.cached = lru_cache(96)(self._evaluate)

    def _evaluate(self, flag, packed):
        vector = np.frombuffer(packed, "<f8")
        voted = np.concatenate(
            [
                logits(layers, vector)[:, :34] > 0
                for key, layers in self.banks.items()
                if key.startswith(flag)
            ]
        )
        voted[:, vector[:34] != 0] = False
        # Preserve the upstream divisors. These are ranking weights, not probabilities.
        scale = 60 if flag == "R" else 120
        empty = 0 if flag == "R" else int((~voted.any(axis=1)).sum())
        return (voted.sum(axis=0) / scale).tolist(), empty

    def predict_normal_single_prio(self, input_f):
        return self.cached("N", np.asarray(input_f, dtype="<f8").tobytes())

    def predict_richii_single_prio(self, input_f):
        return self.cached("R", np.asarray(input_f, dtype="<f8").tobytes())
