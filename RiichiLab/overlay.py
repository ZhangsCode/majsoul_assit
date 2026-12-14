"""Windows composition root for analysis, presentation and optional execution."""

import argparse
import ctypes
import os
import sys
from pathlib import Path


def build_pipeline(config):
    from core.pipeline import Pipeline
    from decision.engine import JsonEngine
    from recognition.reader import TableReader

    return Pipeline(TableReader(), JsonEngine(config))


def run():
    args = argparse.ArgumentParser(description="听风日麻 · 雀魂实战提示")
    args.add_argument(
        "--version",
        action="version",
        version="majsoul_assit " + Path(__file__).with_name("VERSION").read_text("ascii").strip(),
    )
    args.add_argument("--minimized", action="store_true", help="最小化到任务栏")
    args.add_argument("--engine", help="临时选用 engines.json 中的一个引擎")
    options = args.parse_args()
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"
    os.environ["QT_SCALE_FACTOR"] = "1"
    from decision.engine import load_config
    from desktop.autoplay import Autoplay
    from desktop.capture import foreground
    from desktop.pointer import WindowsPointer
    from desktop.session import Session
    from presentation.panel import Panel
    from PyQt5.QtCore import Qt
    from PyQt5.QtWidgets import QApplication, QMessageBox

    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling, True)
    app = QApplication(sys.argv[:1])
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, r"Local\TingFengBoardDisplay2026")
    if mutex and kernel.GetLastError() == 183:
        QMessageBox.information(None, "听风日麻", "提示已在运行，请从任务栏切换到听风日麻。")
        return 0
    try:
        config = load_config(options.engine)
        panel = Panel(config.label)
        player = Autoplay(WindowsPointer())
        session = Session(build_pipeline(config), panel, player=player)
        panel.autoChanged.connect(session.set_automatic)
        player.changed.connect(panel.automatic)
        player.clicked.connect(panel.receipt)
        panel.pauseChanged.connect(session.set_paused)
        panel.closing.connect(session.close)
        app.aboutToQuit.connect(session.close)
        if options.minimized or foreground():
            panel.setAttribute(Qt.WA_ShowWithoutActivating, True)
            panel.showMinimized()
        else:
            panel.show()
        session.start()
    except Exception as exc:
        QMessageBox.critical(None, "听风日麻", str(exc))
        return 1
    return app.exec_()


if __name__ == "__main__":
    sys.exit(run())
