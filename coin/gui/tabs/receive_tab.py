from __future__ import annotations

import io

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap, QImage
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QLineEdit,
    QPushButton, QGroupBox, QApplication,
)


class ReceiveTab(QWidget):
    def __init__(self, rpc, main_window):
        super().__init__()
        self.rpc = rpc
        self.main_window = main_window
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)

        box = QGroupBox("Receive ODC")
        v = QVBoxLayout(box)

        row = QHBoxLayout()
        row.addWidget(QLabel("Wallet:"))
        self.wallet_combo = QComboBox()
        self.wallet_combo.currentIndexChanged.connect(self._update_uri)
        row.addWidget(self.wallet_combo, 1)
        v.addLayout(row)

        self.qr_label = QLabel()
        self.qr_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_label.setMinimumSize(220, 220)
        self.qr_label.setStyleSheet("background: white; border: 1px solid #ddd;")
        v.addWidget(self.qr_label, 0, Qt.AlignmentFlag.AlignLeft)

        v.addWidget(QLabel("Address:"))
        self.addr_edit = QLineEdit()
        self.addr_edit.setReadOnly(True)
        v.addWidget(self.addr_edit)

        v.addWidget(QLabel("odc: URI:"))
        self.uri_edit = QLineEdit()
        self.uri_edit.setReadOnly(True)
        v.addWidget(self.uri_edit)

        row = QHBoxLayout()
        row.addWidget(QLabel("Request amount (optional):"))
        self.amount_edit = QLineEdit()
        self.amount_edit.setPlaceholderText("e.g. 25")
        self.amount_edit.textChanged.connect(self._update_uri)
        row.addWidget(self.amount_edit)
        v.addLayout(row)

        btns = QHBoxLayout()
        copy_addr = QPushButton("Copy address")
        copy_addr.clicked.connect(lambda: self._copy(self.addr_edit.text()))
        copy_uri = QPushButton("Copy URI")
        copy_uri.clicked.connect(lambda: self._copy(self.uri_edit.text()))
        btns.addWidget(copy_addr)
        btns.addWidget(copy_uri)
        btns.addStretch(1)
        v.addLayout(btns)

        layout.addWidget(box)
        layout.addStretch(1)

    def update_wallets(self, wallets):
        current = self.wallet_combo.currentData()
        self.wallet_combo.blockSignals(True)
        self.wallet_combo.clear()
        for w in wallets or []:
            label = f"{w.get('name') or 'wallet'} - {w.get('address')}"
            self.wallet_combo.addItem(label, w.get('address'))
        if current:
            for i in range(self.wallet_combo.count()):
                if self.wallet_combo.itemData(i) == current:
                    self.wallet_combo.setCurrentIndex(i)
                    break
        self.wallet_combo.blockSignals(False)
        self._update_uri()

    def set_address(self, address):
        for i in range(self.wallet_combo.count()):
            if self.wallet_combo.itemData(i) == address:
                self.wallet_combo.setCurrentIndex(i)
                return

    def _update_uri(self):
        addr = self.wallet_combo.currentData() or ""
        self.addr_edit.setText(addr)
        uri = f"odc:{addr}" if addr else ""
        amt = (self.amount_edit.text() or "").strip()
        if addr and amt.isdigit() and int(amt) > 0:
            uri = f"odc:{addr}?amount={amt}"
        self.uri_edit.setText(uri)
        self._render_qr(uri or "odc:")

    def _render_qr(self, text):
        try:
            import qrcode
            img = qrcode.make(text).convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            qimg = QImage.fromData(buf.getvalue(), "PNG")
            pix = QPixmap.fromImage(qimg).scaled(220, 220, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.qr_label.setPixmap(pix)
        except Exception:
            self.qr_label.setText("QR unavailable")

    def _copy(self, text):
        if text:
            QApplication.clipboard().setText(text)
