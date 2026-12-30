"""Desktop GUI entry point (native PyQt6)."""

from __future__ import annotations

import argparse
import sys

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QIcon, QAction
from PyQt6.QtWidgets import QApplication, QSplashScreen, QLabel, QSystemTrayIcon, QMenu, QMessageBox

from .rpc_client import RpcClient
from .main_window import MainWindow


def _make_splash(app):
    # Simple text splash (no image asset dependency).
    splash = QSplashScreen()
    splash.showMessage("Odicoin\nStarting...", Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignBottom)
    splash.setFixedSize(420, 220)
    splash.show()
    app.processEvents()
    return splash


def run(argv=None):
    parser = argparse.ArgumentParser(prog="odicoin-gui")
    parser.add_argument("--rpc", default="127.0.0.1:8433", help="Node RPC host:port")
    parser.add_argument("--dashboard-url", default="http://127.0.0.1:8080")
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1] + (argv or []))
    app.setApplicationName("Odicoin")
    app.setQuitOnLastWindowClosed(False)

    splash = _make_splash(app)
    rpc = RpcClient.from_target(args.rpc)
    win = MainWindow(rpc=rpc, dashboard_url=args.dashboard_url)

    # Tray icon
    tray = QSystemTrayIcon(app)
    tray.setToolTip("Odicoin")
    # use a default icon if available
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
    act_quit.triggered.connect(app.quit)
    menu.addAction(act_show)
    menu.addAction(act_hide)
    menu.addSeparator()
    menu.addAction(act_quit)
    tray.setContextMenu(menu)
    tray.show()

    def show_main():
        splash.finish(win)
        win.show()

    QTimer.singleShot(600, show_main)
    return app.exec()


def main():
    raise SystemExit(run())


if __name__ == "__main__":
    main()
