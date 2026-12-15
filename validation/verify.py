"""Offline regression suite. No screen capture, hotkey registration or system clicks."""

import argparse
import os
import sys
from pathlib import Path

if not __debug__:
    raise SystemExit("Run verification without Python -O.")
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_SCALE_FACTOR"] = "1"
ROOT = Path(__file__).resolve().parents[1] / "src"
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QApplication

from data import check_assets
from features import check_features
from replay import load_fonts, check_grid, check_inputs, replay
from readings import check_crops, check_digits, check_scales
from decision.engine import load_config
from overlay import build_pipeline


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full",
        action="store_true",
        help="Also check scaling, hover, history, wins and simulated Qt input.",
    )
    args = parser.parse_args()
    check_assets()
    check_features()
    check_inputs()
    check_crops()
    check_digits()
    if args.full:
        check_grid()
        check_scales()
    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling, True)
    app = QApplication.instance() or QApplication([])
    load_fonts()
    runs = frames = clicks = 0
    for profile in ("rules", "kobalab"):
        pipe = build_pipeline(load_config(profile))
        try:
            count = replay(pipe, profile, args.full)
            runs += count
            print(f"OK   {profile} / {count} pipeline runs", flush=True)
            if args.full:
                from sequences import (
                    check_dora_motion,
                    check_partial_menus,
                    check_pon_overlays,
                    check_dual_dora,
                    check_short_recording,
                    check_sequences,
                    check_wins,
                )

                n, k = check_sequences(pipe, profile)
                frames += n
                clicks += k
                if profile == "rules":
                    check_pon_overlays(pipe)
                    check_dual_dora(pipe, "3m")
                    n, k = check_short_recording(pipe, "3m")
                    frames += n
                    clicks += k
                    check_wins(pipe)
                    check_dora_motion(pipe)
                    check_partial_menus(pipe)
        finally:
            pipe.close()
    if args.full:
        from sequences import check_hover
        from decision.jianyang import installed

        check_hover()
        if installed():
            from jianyang import check_jianyang

            count, n, k = check_jianyang()
            runs += count
            frames += n
            clicks += k
        else:
            print("SKIP JianYangAI live model replays (optional models not installed).", flush=True)
        print(f"OK   {frames} frames, {clicks} simulated clicks in Qt", flush=True)
    app.quit()
    print(f"PASS  {runs} screenshot pipeline runs, no desktop input.", flush=True)


if __name__ == "__main__":
    main()
