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
        self._continuous = False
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
        self.toggle_btn = QPushButton("Start Mining")
        self.toggle_btn.clicked.connect(self.toggle_mining)
        self.mine_once_btn = QPushButton("Mine one block")
        self.mine_once_btn.clicked.connect(self.mine_once)
        row.addWidget(self.toggle_btn)
        row.addWidget(self.mine_once_btn)
        row.addStretch(1)
        v.addLayout(row)

        note = QLabel("Mining is single-flight on the node. Continuous mode mines the next block after each one finishes. Stop cancels after the in-flight block completes.")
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
        height = info.get("height")
        if self._continuous:
            self.status_label.setText(f"Mining: ON (continuous){' — block #' + str(height) if height is not None else ''}")
        else:
            self.status_label.setText("Mining: active" if mining else "Mining: idle")
        if height is not None:
            self.reward_label.setText(f"Chain height: {height} | Block reward: 50 ODC (plus fees)")

    def toggle_mining(self):
        if self._continuous:
            self._continuous = False
            self.toggle_btn.setText("Start Mining")
            self.status_label.setText("Mining: stopping after current block..." if self._mining else "Mining: idle")
            return
        self._continuous = True
        self.toggle_btn.setText("Stop Mining")
        self.status_label.setText("Mining: ON (continuous)")
        if not self._mining:
            self._start_mine()

    def mine_once(self):
        if self._mining:
            return
        self._start_mine()

    def _start_mine(self):
        if self._mining:
            return
        self._mining = True
        self.mine_once_btn.setEnabled(False)
        self.toggle_btn.setText("Stop Mining" if self._continuous else "Start Mining")
        worker = Worker(self.rpc.mine)
        worker.signals.result.connect(self._mined)
        worker.signals.error.connect(self._mine_err)
        worker.signals.finished.connect(self._mine_done)
        self.main_window.pool.start(worker)

    def _mined(self, block):
        if isinstance(block, dict) and block.get("mining"):
            # node busy; try again shortly if continuous
            if self._continuous:
                from PyQt6.QtCore import QTimer
                QTimer.singleShot(1000, self._maybe_continue)
            return
        height = block.get("index")
        bh = block.get("hash", "")
        reward = 50
        self._session_blocks += 1
        self._session_reward += reward
        self.session_label.setText(f"Session: {self._session_blocks} blocks, {self._session_reward} ODC (est.)")
        self.recent.insertItem(0, f"Block {height}  {str(bh)[:20]}...")
        self.block_mined.emit(block)

    def _mine_err(self, err):
        # show but keep continuous mode decision to user? stop on hard error.
        self._continuous = False
        self.toggle_btn.setText("Start Mining")
        QMessageBox.warning(self, "Mine failed", err)

    def _mine_done(self):
        self._mining = False
        self.mine_once_btn.setEnabled(True)
        if self._continuous:
            self._maybe_continue()
        else:
            self.toggle_btn.setText("Start Mining")

    def _maybe_continue(self):
        if self._continuous and not self._mining:
            self._start_mine()
