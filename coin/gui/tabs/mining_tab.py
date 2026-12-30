from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QGroupBox,
    QListWidget, QMessageBox,
)

from ..worker import Worker


class MiningTab(QWidget):
    block_mined = pyqtSignal(object)

    def __init__(self, rpc, main_window):
        super().__init__()
        self.rpc = rpc
        self.main_window = main_window
        self._mining = False
        self._session_blocks = 0
        self._session_reward = 0
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)

        status_box = QGroupBox("Mining")
        v = QVBoxLayout(status_box)
        self.status_label = QLabel("Mining: idle")
        self.status_label.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.reward_label = QLabel("Block reward: 50 ODC (plus fees)")
        self.session_label = QLabel("Session: 0 blocks, 0 ODC")
        v.addWidget(self.status_label)
        v.addWidget(self.reward_label)
        v.addWidget(self.session_label)

        row = QHBoxLayout()
        self.mine_btn = QPushButton("Mine one block")
        self.mine_btn.clicked.connect(self.mine_once)
        row.addWidget(self.mine_btn)
        row.addStretch(1)
        v.addLayout(row)

        note = QLabel("Mining is single-flight: if a block is already being mined, you'll get a clear 'try again' message. The dashboard stays responsive while mining.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#666;")
        v.addWidget(note)
        layout.addWidget(status_box)

        recent = QGroupBox("Recently mined blocks (this session)")
        rl = QVBoxLayout(recent)
        self.recent = QListWidget()
        rl.addWidget(self.recent)
        layout.addWidget(recent, 1)

    def update_state(self, state):
        info = (state or {}).get("info") or {}
        mining = bool(info.get("mining"))
        self.status_label.setText("Mining: active" if mining else "Mining: idle")
        height = info.get("height")
        if height is not None:
            self.reward_label.setText(f"Chain height: {height} | Block reward: 50 ODC (plus fees)")

    def mine_once(self):
        if self._mining:
            return
        self._mining = True
        self.mine_btn.setEnabled(False)
        self.mine_btn.setText("Mining...")
        worker = Worker(self.rpc.mine)
        worker.signals.result.connect(self._mined)
        worker.signals.error.connect(self._mine_err)
        worker.signals.finished.connect(self._mine_done)
        self.main_window.pool.start(worker)

    def _mined(self, block):
        if isinstance(block, dict) and block.get("mining"):
            QMessageBox.information(self, "Mining", block.get("message") or "A block is already being mined.")
            return
        height = block.get("index")
        bh = block.get("hash", "")
        reward = 50
        self._session_blocks += 1
        self._session_reward += reward
        self.session_label.setText(f"Session: {self._session_blocks} blocks, {self._session_reward} ODC (est.)")
        self.recent.insertItem(0, f"Block {height}  {bh[:20]}...")
        self.block_mined.emit(block)

    def _mine_err(self, err):
        QMessageBox.warning(self, "Mine failed", err)

    def _mine_done(self):
        self._mining = False
        self.mine_btn.setEnabled(True)
        self.mine_btn.setText("Mine one block")
