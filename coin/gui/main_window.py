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
    def __init__(self, rpc: RpcClient | None = None, dashboard_url: str = "http://127.0.0.1:8080", process_manager=None, seed_mode: bool = False):
        super().__init__()
        self.rpc = rpc or RpcClient()
        self.dashboard_url = dashboard_url
        self.process_manager = process_manager
        self.seed_mode = seed_mode
        self.pool = QThreadPool.globalInstance()
        self.state = {"info": {}, "wallets": [], "online": False}
        self._refreshing = False
        self._onion = None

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
        self.lbl_onion = QLabel("Seed: local" if not self.seed_mode else "Onion: starting...")
        self.lbl_height = QLabel("Height: -")
        self.lbl_peers = QLabel("Peers: -")
        self.lbl_mining = QLabel("Mining: -")
        self.lbl_sync = QLabel("Offline")
        for w in (self.lbl_onion, self.lbl_height, self.lbl_peers, self.lbl_mining, self.lbl_sync):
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
        act_copy_onion = QAction("Copy Onion Address", self)
        act_copy_onion.triggered.connect(self.copy_onion_address)
        help_menu.addAction(act_copy_onion)
        act_about = QAction("About Odicoin", self)
        act_about.triggered.connect(self.show_about)
        help_menu.addAction(act_about)

    def _wire_signals(self):
        self.overview_tab.wallet_changed.connect(self.on_wallet_changed)
        self.overview_tab.request_mine.connect(self.mining_tab.toggle_mining)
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
        peers = info.get("peers", 0) or 0
        if mining:
            self.lbl_sync.setText("Mining")
        elif peers > 0:
            self.lbl_sync.setText("Connected / syncing")
        else:
            self.lbl_sync.setText("Running (no peers yet)")
        self.overview_tab.update_state(self.state)
        self.send_tab.update_wallets(self.state["wallets"])
        self.receive_tab.update_wallets(self.state["wallets"])
        self.mining_tab.update_state(self.state)
        self._refresh_onion()
        # refresh tx tab lazily
        if self.tabs.currentWidget() is self.transactions_tab:
            self.transactions_tab.refresh()

    def _refresh_onion(self):
        if not self.seed_mode:
            self.lbl_onion.setText("Mode: Wallet")
            return
        if self._onion:
            self.lbl_onion.setText(f"Onion: {self._onion[:18]}...")
            self._sync_onion_to_overview()
            return
        pm = self.process_manager
        if pm:
            onion = pm.read_onion_from_hs(timeout=0)
            if onion:
                self._onion = onion
                self.lbl_onion.setText(f"Onion: {onion[:18]}...")
                self._sync_onion_to_overview()
                return
        self.lbl_onion.setText("Onion: starting...")

    def _sync_onion_to_overview(self):
        try:
            if hasattr(self, "overview_tab") and self._onion:
                self.overview_tab.onion_label.setText(self._onion)
                self.overview_tab.seed_status_label.setText("Mode: Seed node (hosting)")
                self.overview_tab.seed_hint.setText("Share this onion address so others can connect to your seed. Keep this app running to help the network.")
        except Exception:
            pass

    def copy_onion_address(self):
        if not self._onion and self.process_manager:
            self._onion = self.process_manager.read_onion_from_hs(timeout=0)
        if not self._onion:
            QMessageBox.information(self, "Onion address", "Onion address not ready yet (Tor may still be starting)." if self.seed_mode else "This is wallet mode (no onion service).")
            return
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(self._onion)
        QMessageBox.information(self, "Onion address", f"Copied onion address:\n\n{self._onion}")

    def shutdown(self):
        pm = getattr(self, "process_manager", None)
        if pm:
            try:
                pm.stop_all()
            except Exception:
                pass

    def closeEvent(self, event):
        # If managed mode, closing window should fully quit (stops node/tor).
        if getattr(self, "process_manager", None) is not None:
            self.shutdown()
            event.accept()
            from PyQt6.QtWidgets import QApplication
            QApplication.quit()
            return
        super().closeEvent(event)

    def _on_state_error(self, err):
        # Keep last known data so balance/height don't flash to "—" on transient RPC timeouts.
        prev = getattr(self, "state", {}) or {}
        info = prev.get("info") or {}
        wallets = prev.get("wallets") or []
        self.state = {"online": False, "info": info, "wallets": wallets, "stale": True, "error": str(err)}
        if info.get("height") is not None:
            self.lbl_height.setText(f"Height: {info.get('height')} (stale)")
        else:
            self.lbl_height.setText("Height: -")
        if info.get("peers") is not None:
            self.lbl_peers.setText(f"Peers: {info.get('peers')} (stale)")
        else:
            self.lbl_peers.setText("Peers: -")
        self.lbl_mining.setText("Mining: -")
        self.lbl_sync.setText("Unreachable — retrying...")
        self.overview_tab.update_state(self.state)
        self.mining_tab.update_state(self.state)
        self._refresh_onion()

    def show_encrypt_info(self):
        from PyQt6.QtWidgets import QInputDialog, QLineEdit
        pw, ok = QInputDialog.getText(self, "Encrypt Wallet", "New wallet password:", QLineEdit.EchoMode.Password)
        if not ok or not pw:
            return
        pw2, ok = QInputDialog.getText(self, "Encrypt Wallet", "Confirm password:", QLineEdit.EchoMode.Password)
        if not ok or pw != pw2:
            QMessageBox.warning(self, "Encrypt Wallet", "Passwords did not match.")
            return
        # File-based encryption (safe when node is stopped).
        from pathlib import Path
        import json, os
        from ..wallet_crypto import encrypt_secret, is_encrypted
        from .data_dir import default_data_dir
        candidates = []
        data_dir = default_data_dir()
        candidates += [data_dir / "wallets.json", data_dir / "blockchain.json"]
        candidates += [Path.cwd() / "wallets.json", Path.cwd() / "blockchain.json"]
        path = None
        for cand in candidates:
            if cand.exists():
                path = cand
                break
        if path is None:
            QMessageBox.warning(self, "Encrypt Wallet", "Could not find wallets.json/blockchain.json. Stop node and run: python3 -m coin wallet encrypt")
            return
        try:
            raw = json.loads(path.read_text())
            if path.name == "wallets.json":
                container = raw if isinstance(raw, dict) else {"version": 1, "wallets": raw}
                wallets = container.get("wallets", [])
            else:
                container = raw
                # prefer wallets.json next to blockchain.json
                wpath = path.with_name("wallets.json")
                if wpath.exists():
                    wraw = json.loads(wpath.read_text())
                    container = wraw if isinstance(wraw, dict) else {"version": 1, "wallets": wraw}
                    wallets = container.get("wallets", [])
                    path = wpath
                else:
                    wallets = container.get("wallets", [])
            changed = 0
            for w in wallets:
                sec = w.get("secret", "")
                if sec and not is_encrypted(sec):
                    w["secret"] = encrypt_secret(sec, pw)
                    changed += 1
            container_to_save = container if isinstance(container, dict) else {"version": 1, "wallets": wallets}
            container_to_save["wallets"] = wallets
            path.write_text(json.dumps(container_to_save, indent=2))
            try:
                os.chmod(path, 0o600)
            except Exception:
                pass
            # If we encrypted legacy blockchain.json, migrate wallets out.
            bc = path.with_name("blockchain.json")
            if path.name == "wallets.json" and bc.exists():
                b = json.loads(bc.read_text())
                if b.get("wallets"):
                    b["wallets"] = []
                    b["wallets_file"] = "wallets.json"
                    bc.write_text(json.dumps(b, indent=2))
                    try:
                        os.chmod(bc, 0o600)
                    except Exception:
                        pass
            QMessageBox.information(self, "Encrypted", f"Encrypted {changed} wallet(s) in {path}.\n\nIf the node is running, restart it with --wallet-password-file or ODC_WALLET_PASSWORD.")
        except Exception as e:
            QMessageBox.warning(self, "Encrypt failed", str(e))

    def open_web_dashboard(self):
        import webbrowser
        webbrowser.open(self.dashboard_url)

    def show_about(self):
        QMessageBox.about(self, "About Odicoin",
            "Odicoin Desktop\n\n"
            "A proof-of-work cryptocurrency.\n"
            "Native desktop wallet and node for the Odicoin network.\n\n"
            "Keep your wallet and data directory backed up.")
