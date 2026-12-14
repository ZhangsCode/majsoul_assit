"""Run desktop, interface and policy regression suites without opening the game."""

import os
import subprocess
import sys

from decision.engine import ROOT, load_config


def run(*args):
    print(">", *args, flush=True)
    subprocess.run(args, cwd=ROOT, check=True, env=dict(os.environ, QT_QPA_PLATFORM="offscreen"))


def main():
    if (ROOT / "web").exists() or (ROOT / "server.py").exists():
        raise RuntimeError("检测到旧版网页版文件，请在干净目录中核对发行包。")
    node = load_config("rules").command[0]
    run(sys.executable, "-B", "-E", "-m", "unittest", "discover", "-s", "tests")
    for test in sorted((ROOT / "tests").glob("*.test.js")):
        run(node, str(test.relative_to(ROOT)))
    print("全部验证通过。")


if __name__ == "__main__":
    main()
