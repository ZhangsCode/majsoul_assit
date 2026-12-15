"""Install the pinned offline engine. No third-party pickle objects are instantiated."""

import argparse
import concurrent.futures
import hashlib
import pickletools
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote
from urllib.request import urlopen

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from decision.jianyang import COMMIT, FAMILIES, HOME, MANIFEST, width

URL = f"https://raw.githubusercontent.com/747929791/MahjongAI/{COMMIT}/"
LIMIT = 6 * 1024 * 1024


def checked(name, data):
    expected = MANIFEST["sha256"][name]
    if name.endswith(".py") and hashlib.sha256(data).hexdigest() != expected:
        data = data.replace(b"\r\n", b"\n")
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("文件校验失败 " + name)
    return data


def read_source(name, source):
    if source is not None:
        with (source / name).open("rb") as stream:
            return checked(name, stream.read(LIMIT + 1))
    for attempt in range(4):
        try:
            with urlopen(URL + quote(name), timeout=35) as response:
                return checked(name, response.read(LIMIT + 1))
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def parameters(data, layers):
    """Read only the contiguous numeric byte strings from verified sklearn 0.19.2 files."""
    values = {"coefs_": [], "intercepts_": []}
    target = previous = None
    metadata = set()
    for op, arg, _ in pickletools.genops(data):
        if op.name == "BINUNICODE":
            if arg in values:
                target = arg
            elif arg == "loss_curve_":
                break
            metadata.add(arg)
        if target and op.name in ("BINBYTES", "SHORT_BINBYTES"):
            if previous != "NEWFALSE" or len(arg) % 8:
                raise ValueError("权重存储格式异常")
            values[target].append(np.frombuffer(arg, dtype="<f8"))
        previous = op.name
    if not {"0.19.2", "relu", "logistic", "multilabel-indicator", "f8"} <= metadata:
        raise ValueError("模型版本或激活函数不匹配")
    weights, biases = values["coefs_"], values["intercepts_"]
    if len(weights) != len(biases) or len(weights) != len(layers) - 1:
        raise ValueError("网络层数不匹配")
    arrays = []
    for i, (w, b) in enumerate(zip(weights, biases)):
        if w.size != layers[i] * layers[i + 1] or b.size != layers[i + 1]:
            raise ValueError("网络形状不匹配")
        arrays.extend((w, b))
    row = np.concatenate(arrays).astype("<f8", copy=False)
    if not np.isfinite(row).all():
        raise ValueError("网络参数不是有限数值")
    return row


def family_names(key, layers):
    prefix = f"agents/utils/clfs/{key[0]}_{layers[1:-1]}_RELU_"
    return sorted(name for name in MANIFEST["sha256"] if name.startswith(prefix))


def install(source, home=HOME):
    home.mkdir(parents=True, exist_ok=True)
    print(
        (
            "从本地目录导入。"
            if source
            else "正在从 GitHub 读取 747929791/MahjongAI 的固定版本，首次约 806 MB。"
        ),
        flush=True,
    )
    with tempfile.TemporaryDirectory(dir=home) as tmp:
        stage = Path(tmp)
        for name in MANIFEST["sha256"]:
            if name.endswith(".py"):
                dest = stage / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(read_source(name, source))
        print("决策源码已核对，正在转换本地模型。", flush=True)
        for key, (count, layers) in FAMILIES.items():
            names = family_names(key, layers)
            if len(names) != count:
                raise ValueError("模型清单不完整")
            expected = MANIFEST["arrays"][key]
            path = home / (key + ".bin")
            if path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() == expected:
                print(f"{key}  复用 {count} 个已校验模型", flush=True)
                continue
            # Save each completed family independently so interrupted downloads can resume.
            dest = stage / path.name
            with dest.open("wb") as f, concurrent.futures.ThreadPoolExecutor(4) as pool:

                def convert(name):
                    return parameters(read_source(name, source), layers)

                for index, row in enumerate(pool.map(convert, names), 1):
                    f.write(row.tobytes())
                    if index % 5 == 0:
                        print(f"  {key}  {index}/{count}", flush=True)
            if (
                dest.stat().st_size != count * width(layers) * 8
                or hashlib.sha256(dest.read_bytes()).hexdigest() != expected
            ):
                raise ValueError("转换结果不匹配 " + key)
            dest.replace(path)
            print(f"{key}  {count} 个模型已转换并校验", flush=True)
        for name in MANIFEST["sha256"]:
            if name.endswith(".py"):
                dest = home / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                (stage / name).replace(dest)
        (stage / "installed.txt").write_text(COMMIT, encoding="ascii")
        (stage / "installed.txt").replace(home / "installed.txt")
    print("JianYangAI 已就绪，148 个普通模型，80 个立直模型。")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="安装固定版本的 JianYangAI 及 228 个模型。")
    cli.add_argument("--source", type=Path, help="从本地上游目录导入，省略时从 GitHub 读取")
    args = cli.parse_args()
    try:
        install(args.source)
    except (OSError, ValueError, KeyError) as exc:
        print(f"JianYangAI 安装失败，请核对来源、网络或目录权限后重试。{exc}", file=sys.stderr)
        sys.exit(1)
