"""Explicit installation of a pinned Windows CPU model, outside the distributable."""

import argparse
import sys
import tempfile
from pathlib import Path
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from decision.mortal import COMMIT, FILES, HOME, LIMIT, REPOSITORY, checked, supported, verify


def fetch(name, source):
    if source:
        with (source / name).open("rb") as stream:
            return checked(name, stream.read(LIMIT + 1))
    for url in (
        f"https://api.github.com/repos/{REPOSITORY}/contents/{name}?ref={COMMIT}",
        f"https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{name}",
    ):
        request = Request(url, headers={"Accept": "application/vnd.github.raw+json"})
        try:
            with urlopen(request, timeout=30) as stream:
                return checked(name, stream.read(LIMIT + 1))
        except OSError:
            continue
    raise OSError(f"无法下载 {name}，可使用 --from-dir 指向固定提交的源目录。")


def install(source, home=HOME):
    home.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home.parent) as tmp:
        stage = Path(tmp)
        for name in FILES:
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(fetch(name, source))
            print("已校验", name, flush=True)
        verify(stage)
        if not home.exists():
            stage.rename(home)
        else:
            for name in FILES:
                dest = home / name
                if not dest.resolve().is_relative_to(home.resolve()):
                    raise ValueError("安装路径异常")
                dest.parent.mkdir(exist_ok=True, parents=True)
                (stage / name).replace(dest)
        verify(home)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-dir", type=Path, help="离线源目录，保持上游文件名和子目录")
    parser.add_argument("--check", action="store_true", help="仅校验并试算，不下载")
    opt = parser.parse_args()
    if not supported():
        sys.exit("这个可选引擎需要 Windows x64 和 CPython 3.12。")
    print(f"第三方模型 {REPOSITORY} @ {COMMIT}  (AGPL-3.0)")
    try:
        if not opt.check:
            install(opt.from_dir)
        verify()
        from decision.mortal.local import LocalBot

        bot = LocalBot()
        print("本机 CPU 推理自检通过", bot.smoke())
    except ImportError as exc:
        sys.exit(f"缺少 {exc.name}，请按使用说明安装 Mortal 依赖。")
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"本地模型安装或试算失败 {exc}")


if __name__ == "__main__":
    main()
