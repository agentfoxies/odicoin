"""Desktop GUI entry point (native PyQt6)."""

from __future__ import annotations

import argparse
import os
import sys

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QMessageBox, QSplashScreen, QSystemTrayIcon

from .data_dir import ensure_data_dir
from .main_window import MainWindow
from .process_manager import ProcessManager, TorNotFoundError
from .rpc_client import RpcClient
from .wizard import maybe_run_wizard


def _make_splash(app):
    splash = QSplashScreen()
    splash.showMessage(
        "Odicoin\nStarting...",
        Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom,
    )
    splash.setFixedSize(420, 220)
    splash.show()
    app.processEvents()
    return splash


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="odicoin-gui")
    parser.add_argument("--rpc", default=None, help="Node RPC host:port (manual mode). If omitted, GUI can manage a local node.")
    parser.add_argument("--dashboard-url", default=None)
    parser.add_argument("--managed", action="store_true", help="Start local Tor/node automatically (uses data dir).")
    parser.add_argument("--seed-mode", action="store_true", help="Run as seed node (starts Tor hidden service).")
    parser.add_argument("--data-dir", default=None, help="Override data directory.")
    parser.add_argument("--no-tray", action="store_true")
    parser.add_argument("--skip-wizard", action="store_true")
    return parser.parse_args(argv)


def run(argv=None):
    args = _parse_args(argv)

    if args.skip_wizard:
        os.environ["ODC_SKIP_WIZARD"] = "1"

    app = QApplication(sys.argv[:1] + (argv or []))
    app.setApplicationName("Odicoin")
    app.setQuitOnLastWindowClosed(False)

    exe_name = os.path.basename(sys.executable).lower()
    seed_mode = bool(
        args.seed_mode
        or os.environ.get("ODC_BUILD_MODE") == "seed"
        or os.environ.get("ODC_SEED_MODE") == "1"
        or ("seed" in exe_name and getattr(sys, "frozen", False))
    )
    managed = bool(args.managed or os.environ.get("ODC_MANAGED") == "1" or (getattr(sys, "frozen", False) and not args.rpc))
    data_dir = ensure_data_dir(args.data_dir)

    splash = _make_splash(app)

    # Wizard (first run / no blockchain file yet)
    if not maybe_run_wizard(data_dir=data_dir, seed_mode=seed_mode):
        return 0

    pm = None
    rpc_target = args.rpc
    dashboard_url = args.dashboard_url

    if managed and not rpc_target:
        pm = ProcessManager(data_dir=data_dir)
        try:
            peers = [] if seed_mode else pm.load_seed_peers()
            needs_tor = seed_mode or any(".onion" in p for p in peers) or os.environ.get("ODC_START_TOR") == "1"
            if needs_tor:
                splash.showMessage("Odicoin\nStarting Tor...", Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom)
                app.processEvents()
                pm.start_tor(seed_mode=seed_mode)
            splash.showMessage("Odicoin\nStarting node...", Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom)
            app.processEvents()
            pm.start_node(seed_mode=seed_mode, peer_list=peers, wallet_password=os.environ.get("ODC_WALLET_PASSWORD"))
            rpc_target = f"127.0.0.1:{pm.rpc_port}"
            dashboard_url = dashboard_url or f"http://127.0.0.1:8080"
            # wait for RPC in background-ish small loop with UI pump
            import time
            deadline = time.time() + 30
            ready = False
            while time.time() < deadline:
                app.processEvents()
                try:
                    RpcClient.from_target(rpc_target).call("getinfo", timeout=1)
                    ready = True
                    break
                except Exception:
                    time.sleep(0.25)
            if not ready:
                # Still open UI; it will show offline and retry.
                pass
        except TorNotFoundError as e:
            QMessageBox.critical(None, "Tor not found", str(e))
            if pm:
                pm.stop_all()
            return 1
        except Exception as e:
            QMessageBox.critical(None, "Startup failed", str(e))
            if pm:
                pm.stop_all()
            return 1
    else:
        rpc_target = rpc_target or "127.0.0.1:8433"
        dashboard_url = dashboard_url or "http://127.0.0.1:8080"

    rpc = RpcClient.from_target(rpc_target)
    win = MainWindow(rpc=rpc, dashboard_url=dashboard_url, process_manager=pm, seed_mode=seed_mode)

    tray = None
    if not args.no_tray:
        tray = QSystemTrayIcon(app)
        tray.setToolTip("Odicoin")
        icon = app.windowIcon()
        if icon.isNull():
            icon = QIcon.fromTheme("applications-internet")
        tray.setIcon(icon)
        menu = QMenu()
        act_show = QAction("Show Odicoin")
        act_show.triggered.connect(win.show)
        act_show.triggered.connect(win.raise_)
        act_hide = QAction("Hide")
        act_hide.triggered.connect(win.hide)
        act_quit = QAction("Quit")
        def _quit():
            try:
                win.shutdown()
            finally:
                app.quit()
        act_quit.triggered.connect(_quit)
        menu.addAction(act_show)
        menu.addAction(act_hide)
        menu.addSeparator()
        menu.addAction(act_quit)
        tray.setContextMenu(menu)
        tray.show()

    def show_main():
        splash.finish(win)
        win.show()

    QTimer.singleShot(300, show_main)
    code = app.exec()

    # Ensure child processes are stopped.
    try:
        win.shutdown()
    except Exception:
        pass
    return code


def main():
    # Support frozen packaged node subprocess: `Odicoin --internal-node serve ...`
    if len(sys.argv) > 1 and sys.argv[1] == "--internal-node":
        from coin.cli import main as coin_main
        sys.argv = [sys.argv[0]] + sys.argv[2:]
        coin_main()
        return
    raise SystemExit(run())


if __name__ == "__main__":
    main()
