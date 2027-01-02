"""Windows composition root for analysis, presentation and optional execution."""

import argparse
import ctypes
import os
import sys
import time
from pathlib import Path

from core import APP_NAME


def trace_actions(player):
    """Opt-in, bounded troubleshooting. No frames, hand contents, names or coordinates."""
    path = Path(__file__).resolve().parents[1] / "local" / "actions.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    start = time.monotonic()
    previous = None
    path.write_text("0.00  仅记录控制状态变化，15 分钟后停止记录。\n", encoding="utf-8")

    def record(active, note):
        nonlocal previous
        elapsed = time.monotonic() - start
        if elapsed >= 900 or (active, note) == previous:
            return
        previous = (active, note)
        try:
            with path.open("a", encoding="utf-8") as output:
                output.write(f"{elapsed:.2f}  {'自动' if active else '手动'}  {note}\n")
        except OSError:
            pass

    player.changed.connect(record)

    def receipt(label, result):
        engine = result.reply.get("strategy")
        if engine in {"Mortal 本地", "Akagi 云端", "JianYangAI", "Kobalab 牌效", "日麻规则"}:
            record(player.active, "已提交 · " + engine + " · " + label)

    player.clicked.connect(receipt)


def build_pipeline(config):
    from core.pipeline import Pipeline
    from decision.engine import JsonEngine
    from recognition.reader import TableReader

    return Pipeline(TableReader(), JsonEngine(config))


def bind_engines(panel, session, configs, start_key):
    from decision.engine import JsonEngine, remember_engine
    from decision.jianyang import installed
    from decision import mortal

    startup = [start_key]

    def choose(key):
        if key == "akagi":
            from decision.mortal.cloud import Account

            session.hold_input("确认云端服务")
            session.invalidate()
            try:
                Account.read()
            except (ValueError, ImportError):
                panel.switched(key, "需要单独配置密钥，请运行「配置云端.cmd」。本次未联网。")
                return
            if not panel.confirm_cloud():
                panel.switched(key, "已取消云端推理，本次未联网。")
                return
        if key == "mortal" and not mortal.installed():
            session.hold_input("核对原引擎")
            session.invalidate()
            panel.switched(
                key, "本地 Mortal 需要 Python 3.12 x64，请先运行「安装Mortal.cmd」。"
            )
            return
        if key == "jianyang" and not installed():
            session.hold_input("核对原引擎")
            session.invalidate()
            panel.switched(key, "请双击项目中的「安装JianYangAI.cmd」，完成后再选择。")
            return
        session.switch_engine(key, JsonEngine(configs[key]))

    def changed(key, error):
        panel.switched(key, error)
        if startup:
            startup.clear()
        elif not error and key != "akagi":
            try:
                remember_engine(key)
            except OSError:
                panel.origin.setText("本次已切换，无法保存本机偏好")

    panel.engineRequested.connect(choose)
    session.engineChanged.connect(changed)
    if start_key != panel.current_key:
        panel.loading(start_key)
        choose(start_key)
        if not session.switching:
            startup.clear()
    else:
        startup.clear()


def run():
    args = argparse.ArgumentParser(description=f"{APP_NAME} · 雀魂麻将识别、决策、提示与控制")
    args.add_argument(
        "--version",
        action="version",
        version=APP_NAME + " " + Path(__file__).with_name("VERSION").read_text("ascii").strip(),
    )
    args.add_argument("--minimized", action="store_true", help="最小化到任务栏")
    args.add_argument(
        "--debug", action="store_true", help="本次运行记录牌局、异常帧和自动操作到 local/debug"
    )
    args.add_argument("--engine", help="临时选用 engines.json 中的一个引擎")
    args.add_argument(
        "--trace-actions",
        action="store_true",
        help="将 15 分钟内的控制状态变化记录到 local/actions.log",
    )
    options = args.parse_args()
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except AttributeError:
        pass
    os.environ["QT_AUTO_SCREEN_SCALE_FACTOR"] = "0"
    os.environ["QT_SCALE_FACTOR"] = "1"
    from decision.engine import load_config, menu_configs, saved_engine
    from desktop.autoplay import Autoplay
    from desktop.capture import foreground
    from desktop.debug import Recorder
    from desktop.focus import FocusRecovery
    from desktop.pointer import WindowsPointer
    from desktop.session import Session
    from presentation.panel import Panel
    from PyQt5.QtCore import Qt, QTimer, QUrl
    from PyQt5.QtGui import QDesktopServices
    from PyQt5.QtWidgets import QApplication, QMessageBox

    QApplication.setAttribute(Qt.AA_DisableHighDpiScaling, True)
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel.CreateMutexW(None, False, rf"Local\{APP_NAME}_desktop")
    if mutex and kernel.GetLastError() == 183:
        QMessageBox.information(
            None, APP_NAME, f"{APP_NAME} 已在运行，请从任务栏切换到助手面板。"
        )
        return 0
    try:
        configs = menu_configs()
        requested = options.engine or saved_engine()
        if options.engine and options.engine not in configs:
            raise ValueError("找不到指定引擎，请检查 engines.json。")
        desired = configs.get(requested) or load_config()
        if desired.key == "akagi" and "rules" not in configs:
            raise ValueError("云端服务需要可用的本地规则引擎。")
        config = (
            configs.get("rules", desired)
            if desired.warmup or desired.key == "akagi"
            else desired
        )
        panel = Panel(
            config.label, engines={k: v.label for k, v in configs.items()}, selected=config.key
        )
        pointer = WindowsPointer()
        player = Autoplay(pointer)
        if options.trace_actions:
            trace_actions(player)
        debug = Recorder()
        session = Session(
            build_pipeline(config), panel, player=player, debug=debug, refocus=FocusRecovery()
        )
        panel.debug.toggled.connect(session.set_debug)
        panel.debug.setChecked(options.debug)

        def open_replays():
            home = debug.stalls.clips.home
            try:
                home.mkdir(exist_ok=True, parents=True)
                if QDesktopServices.openUrl(QUrl.fromLocalFile(str(home))):
                    return
            except OSError:
                pass
            QMessageBox.warning(panel, "无法打开回放目录", str(home))

        panel.replays.clicked.connect(open_replays)
        player.clicked.connect(debug.clicked)
        stats = QTimer(panel)
        stats.timeout.connect(
            lambda: panel.debug_note.setText(
                debug.summary(session.pipeline.engine.config.key)
                if debug.enabled
                else "关闭时不写入调试样本"
            )
        )
        stats.start(1000)
        bind_engines(panel, session, configs, desired.key)
        panel.clip.toggled.connect(session.set_recording)
        session.set_recording(panel.clip.isChecked())
        panel.autoChanged.connect(session.set_automatic)
        player.changed.connect(panel.automatic)
        player.clicked.connect(panel.receipt)
        panel.pauseChanged.connect(session.set_paused)
        panel.closing.connect(session.close)
        app.aboutToQuit.connect(session.close)
        app.aboutToQuit.connect(pointer.hotkey.close)
        if not pointer.hotkey.bind(session.toggle_automatic):
            panel.automatic(False, "F8 已被占用。释放后可勾选自动打牌重试。")
        if options.minimized or foreground():
            panel.setAttribute(Qt.WA_ShowWithoutActivating, True)
            panel.showMinimized()
        else:
            panel.show()
        session.start()
    except Exception as exc:
        QMessageBox.critical(None, APP_NAME, str(exc))
        return 1
    return app.exec_()


if __name__ == "__main__":
    sys.exit(run())
