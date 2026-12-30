"""Native Qt main window for Odicoin (no webview)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer, QThreadPool
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import (
    QMainWindow, QTabWidget, QLabel, QWidget, QStatusBar, QMessageBox,
)

from .rpc_client import RpcClient
from .worker import Worker
from .tabs.overview_tab import OverviewTab
from .tabs.send_tab import SendTab
from .tabs.receive_tab import ReceiveTab
from .tabs.transactions_tab import TransactionsTab
from .tabs.mining_tab import MiningTab


class MainWindow(QMainWindow):
    def __init__(self, rpc: RpcClient | None = None, dashboard_url: str = "http://127.0.0.1:8080"):
        super().__init__()
        self.rpc = rpc or RpcClient()
        self.dashboard_url = dashboard_url
        self.pool = QThreadPool.globalInstance()
        self.state = {"info": {}, "wallets": [], "online": False}
        self._refreshing = False

        self.setWindowTitle("Odicoin")
        self.resize(980, 680)

        self.tabs = QTabWidget()
        self.setCentralWidget(self.tabs)

        self.overview_tab = OverviewTab(self.rpc, self)
        self.send_tab = SendTab(self.rpc, self)
        self.receive_tab = ReceiveTab(self.rpc, self)
        self.transactions_tab = TransactionsTab(self.rpc, self)
        self.mining_tab = MiningTab(self.rpc, self)

        self.tabs.addTab(self.overview_tab, "Overview")
        self.tabs.addTab(self.send_tab, "Send")
        self.tabs.addTab(self.receive_tab, "Receive")
        self.tabs.addTab(self.transactions_tab, "Transactions")
        self.tabs.addTab(self.mining_tab, "Mining")

        self._build_status_bar()
        self._build_menu()
        self._wire_signals()

        self.timer = QTimer(self)
        self.timer.setInterval(5000)
        self.timer.timeout.connect(self.refresh_state)
        self.timer.start()
        QTimer.singleShot(100, self.refresh_state)

    def _build_status_bar(self):
        sb = QStatusBar()
        self.setStatusBar(sb)
        self.lbl_height = QLabel("Height: -")
        self.lbl_peers = QLabel("Peers: -")
        self.lbl_mining = QLabel("Mining: -")
        self.lbl_sync = QLabel("Offline")
        for w in (self.lbl_height, self.lbl_peers, self.lbl_mining, self.lbl_sync):
            sb.addPermanentWidget(w)

    def _build_menu(self):
        mb = self.menuBar()

        file_menu = mb.addMenu("File")
        act_refresh = QAction("Refresh", self)
        act_refresh.triggered.connect(self.refresh_state)
        file_menu.addAction(act_refresh)
        file_menu.addSeparator()
        act_quit = QAction("Quit", self)
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        wallet_menu = mb.addMenu("Wallet")
        act_new = QAction("Create Wallet…", self)
        act_new.triggered.connect(self.overview_tab.prompt_create_wallet)
        wallet_menu.addAction(act_new)
        act_encrypt = QAction("Encrypt Wallet…", self)
        act_encrypt.triggered.connect(self.show_encrypt_info)
        wallet_menu.addAction(act_encrypt)

        mining_menu = mb.addMenu("Mining")
        act_mine_one = QAction("Mine One Block", self)
        act_mine_one.triggered.connect(self.mining_tab.mine_once)
        mining_menu.addAction(act_mine_one)

        help_menu = mb.addMenu("Help")
        act_web = QAction("Open Web Dashboard", self)
        act_web.triggered.connect(self.open_web_dashboard)
        help_menu.addAction(act_web)
        act_about = QAction("About Odicoin", self)
        act_about.triggered.connect(self.show_about)
        help_menu.addAction(act_about)

    def _wire_signals(self):
        self.overview_tab.wallet_changed.connect(self.on_wallet_changed)
        self.overview_tab.request_mine.connect(self.mining_tab.mine_once)
        self.send_tab.tx_sent.connect(self.refresh_state)
        self.mining_tab.block_mined.connect(self.refresh_state)

    def on_wallet_changed(self, address: str):
        self.receive_tab.set_address(address)
        self.transactions_tab.set_address(address)
        self.send_tab.set_sender(address)

    def refresh_state(self):
        if self._refreshing:
            return
        self._refreshing = True
        worker = Worker(self.rpc.getstate)
        worker.signals.result.connect(self._on_state)
        worker.signals.error.connect(self._on_state_error)
        worker.signals.finished.connect(lambda: setattr(self, "_refreshing", False))
        self.pool.start(worker)

    def _on_state(self, state):
        self.state = {"online": True, "info": state.get("info", {}), "wallets": state.get("wallets", [])}
        info = self.state["info"]
        self.lbl_height.setText(f"Height: {info.get('height', '-')}")
        self.lbl_peers.setText(f"Peers: {info.get('peers', '-')}")
        mining = info.get("mining")
        self.lbl_mining.setText("Mining: active" if mining else "Mining: idle")
        self.lbl_sync.setText("Synced / Live")
        self.overview_tab.update_state(self.state)
        self.send_tab.update_wallets(self.state["wallets"])
        self.receive_tab.update_wallets(self.state["wallets"])
        self.mining_tab.update_state(self.state)
        # refresh tx tab lazily
        if self.tabs.currentWidget() is self.transactions_tab:
            self.transactions_tab.refresh()

    def _on_state_error(self, err):
        self.state = {"online": False, "info": {}, "wallets": []}
        self.lbl_height.setText("Height: -")
        self.lbl_peers.setText("Peers: -")
        self.lbl_mining.setText("Mining: -")
        self.lbl_sync.setText("Offline")
        self.overview_tab.update_state(self.state)
        self.mining_tab.update_state(self.state)

    def show_encrypt_info(self):
        QMessageBox.information(self, "Encrypt Wallet",
            "Use the CLI for wallet encryption in this prototype:\n\n"
            "  python3 -m coin wallet encrypt\n\n"
            "Then start with --wallet-password-file / ODC_WALLET_PASSWORD.")

    def open_web_dashboard(self):
        import webbrowser
        webbrowser.open(self.dashboard_url)

    def show_about(self):
        QMessageBox.about(self, "About Odicoin",
            "Odicoin Desktop\n\n"
            "A small proof-of-work cryptocurrency (prototype).\n"
            "Native Qt interface. Node RPC + local wallet.\n\n"
            "Not audited. Do not use for money you cannot afford to lose.")
