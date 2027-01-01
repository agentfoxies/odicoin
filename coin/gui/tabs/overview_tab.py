from __future__ import annotations

from PyQt6.QtCore import pyqtSignal, QTimer
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
    QLineEdit, QTableWidget, QTableWidgetItem, QGroupBox, QMessageBox,
)

from ..worker import Worker


class OverviewTab(QWidget):
    wallet_changed = pyqtSignal(str)
    request_mine = pyqtSignal()

    def __init__(self, rpc, main_window):
        super().__init__()
        self.rpc = rpc
        self.main_window = main_window
        self.wallets = []
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        left = QVBoxLayout()
        self.balance_label = QLabel("0 ODC")
        self.balance_label.setStyleSheet("font-size: 28px; font-weight: 700;")
        self.pending_label = QLabel("Pending: -")
        self.total_label = QLabel("Total: -")
        left.addWidget(QLabel("Balance"))
        left.addWidget(self.balance_label)
        left.addWidget(self.pending_label)
        left.addWidget(self.total_label)
        top.addLayout(left, 2)

        right = QVBoxLayout()
        self.wallet_combo = QComboBox()
        self.wallet_combo.currentIndexChanged.connect(self._emit_wallet)
        right.addWidget(QLabel("Wallet"))
        right.addWidget(self.wallet_combo)

        addr_row = QHBoxLayout()
        self.addr_edit = QLineEdit()
        self.addr_edit.setReadOnly(True)
        self.addr_edit.setPlaceholderText("No wallet")
        copy_btn = QPushButton("Copy address")
        copy_btn.clicked.connect(self._copy_address)
        addr_row.addWidget(self.addr_edit)
        addr_row.addWidget(copy_btn)
        right.addLayout(addr_row)

        mine_row = QHBoxLayout()
        self.mine_btn = QPushButton("Start/Stop Mining")
        self.mine_btn.clicked.connect(self.request_mine.emit)
        self.create_btn = QPushButton("Create wallet")
        self.create_btn.clicked.connect(self.prompt_create_wallet)
        mine_row.addWidget(self.mine_btn)
        mine_row.addWidget(self.create_btn)
        right.addLayout(mine_row)
        top.addLayout(right, 3)
        layout.addLayout(top)

        chain_box = QGroupBox("Chain / network")
        chain = QHBoxLayout(chain_box)
        self.height_label = QLabel("Height: -")
        self.hash_label = QLabel("Tip: -")
        self.peers_label = QLabel("Peers: -")
        self.mempool_label = QLabel("Mempool: -")
        for w in (self.height_label, self.hash_label, self.peers_label, self.mempool_label):
            chain.addWidget(w)
        layout.addWidget(chain_box)

        seed_box = QGroupBox("Seed / hosting")
        seed_layout = QVBoxLayout(seed_box)
        self.seed_status_label = QLabel("Mode: Wallet")
        self.onion_label = QLineEdit()
        self.onion_label.setReadOnly(True)
        self.onion_label.setPlaceholderText("No onion address (Wallet mode)")
        onion_row = QHBoxLayout()
        onion_row.addWidget(self.onion_label, 1)
        self.copy_onion_btn = QPushButton("Copy onion address")
        self.copy_onion_btn.clicked.connect(self._copy_onion)
        onion_row.addWidget(self.copy_onion_btn)
        seed_layout.addWidget(self.seed_status_label)
        seed_layout.addLayout(onion_row)
        self.seed_hint = QLabel("Run Odicoin Seed to host a node and get a shareable .onion address.")
        self.seed_hint.setWordWrap(True)
        self.seed_hint.setStyleSheet("color:#666;")
        seed_layout.addWidget(self.seed_hint)
        layout.addWidget(seed_box)

        peers_box = QGroupBox("Peers")
        p_layout = QVBoxLayout(peers_box)
        self.peers_table = QTableWidget(0, 4)
        self.peers_table.setHorizontalHeaderLabels(["Host", "Port", "Height", "Encrypted"])
        self.peers_table.horizontalHeader().setStretchLastSection(True)
        p_layout.addWidget(self.peers_table)
        layout.addWidget(peers_box, 1)

        self.msg = QLabel("")
        self.msg.setStyleSheet("color: #666;")
        layout.addWidget(self.msg)

        self.peers_timer = QTimer(self)
        self.peers_timer.setInterval(5000)
        self.peers_timer.timeout.connect(self.refresh_peers)
        self.peers_timer.start()

    def _emit_wallet(self):
        addr = self.wallet_combo.currentData()
        if addr:
            self.addr_edit.setText(addr)
            self.wallet_changed.emit(addr)

    def _copy_address(self):
        from PyQt6.QtWidgets import QApplication
        addr = self.addr_edit.text().strip()
        if addr:
            QApplication.clipboard().setText(addr)
            self.msg.setText("Address copied.")

    def _copy_onion(self):
        from PyQt6.QtWidgets import QApplication
        onion = self.onion_label.text().strip()
        if onion:
            QApplication.clipboard().setText(onion)
            self.msg.setText("Onion address copied.")

    def prompt_create_wallet(self):
        from PyQt6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getText(self, "Create Wallet", "Wallet name (optional):")
        if not ok:
            return
        worker = Worker(self.rpc.createwallet, name.strip())
        worker.signals.result.connect(self._wallet_created)
        worker.signals.error.connect(lambda e: QMessageBox.warning(self, "Create wallet failed", e))
        self.main_window.pool.start(worker)

    def _wallet_created(self, result):
        self.msg.setText(f"Created wallet {result.get('name')}: {result.get('address')}")
        self.main_window.refresh_state()

    def update_state(self, state):
        info = state.get("info") or {}
        wallets = state.get("wallets") or []
        self.wallets = wallets
        current = self.wallet_combo.currentData()
        self.wallet_combo.blockSignals(True)
        self.wallet_combo.clear()
        for w in wallets:
            label = f"{w.get('name') or 'wallet'} ({w.get('address')})"
            self.wallet_combo.addItem(label, w.get("address"))
        # restore selection
        idx = 0
        if current:
            for i in range(self.wallet_combo.count()):
                if self.wallet_combo.itemData(i) == current:
                    idx = i
                    break
        if self.wallet_combo.count() > 0:
            self.wallet_combo.setCurrentIndex(idx)
        self.wallet_combo.blockSignals(False)
        self._emit_wallet()

        # balance for selected
        addr = self.wallet_combo.currentData()
        bal = None
        for w in wallets:
            if w.get("address") == addr:
                bal = w.get("balance")
                break
        total = sum((w.get("balance") or 0) for w in wallets)
        self.balance_label.setText(f"{bal if bal is not None else '-'} ODC")
        self.pending_label.setText(f"Mempool pending txs: {info.get('pending', '-')}")
        self.total_label.setText(f"All wallets total: {total} ODC")
        self.height_label.setText(f"Height: {info.get('height', '-')}")
        bh = info.get('best_hash') or '-'
        self.hash_label.setText(f"Tip: {bh[:16]}..." if isinstance(bh, str) and len(bh) > 16 else f"Tip: {bh}")
        self.peers_label.setText(f"Peers: {info.get('peers', '-')}")
        self.mempool_label.setText(f"Mempool: {info.get('pending', '-')} txs")
        # seed/hosting info
        mw = self.main_window
        if getattr(mw, "seed_mode", False):
            onion = getattr(mw, "_onion", None)
            self.seed_status_label.setText("Mode: Seed node (hosting)")
            if onion:
                self.onion_label.setText(onion)
                self.seed_hint.setText("Share this onion address so others can connect to your seed. Keep this app running to help the network.")
            else:
                self.onion_label.setText("")
                self.onion_label.setPlaceholderText("Starting Tor / waiting for onion address...")
                self.seed_hint.setText("Tor is starting. Your .onion address will appear here when ready.")
        else:
            self.seed_status_label.setText("Mode: Wallet")
            self.onion_label.setText("")
            self.onion_label.setPlaceholderText("No onion address (Wallet mode)")
            self.seed_hint.setText("Run Odicoin Seed to host a node and get a shareable .onion address.")
        if not state.get("online"):
            if state.get("stale") and (state.get("wallets") or state.get("info")):
                self.msg.setText("Connection issue (showing last known data). Retrying...")
            else:
                self.msg.setText("Starting node / connecting... If this keeps happening, check logs in the Odicoin data folder.")

    def refresh_peers(self):
        if not self.main_window.state.get("online"):
            return
        worker = Worker(self.rpc.getpeers)
        worker.signals.result.connect(self._set_peers)
        self.main_window.pool.start(worker)

    def _set_peers(self, peers):
        self.peers_table.setRowCount(len(peers or []))
        for i, p in enumerate(peers or []):
            self.peers_table.setItem(i, 0, QTableWidgetItem(str(p.get("host") or "")))
            self.peers_table.setItem(i, 1, QTableWidgetItem(str(p.get("port") or "")))
            self.peers_table.setItem(i, 2, QTableWidgetItem(str(p.get("height") or "")))
            self.peers_table.setItem(i, 3, QTableWidgetItem("yes" if p.get("encrypted") else "no"))
