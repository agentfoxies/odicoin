from __future__ import annotations

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QLineEdit,
    QPushButton, QMessageBox, QGroupBox, QListWidget, QTextEdit,
)

from ..worker import Worker


def _parse_odc_uri(text: str):
    text = (text or "").strip()
    if not text.lower().startswith("odc:"):
        return None
    body = text[4:]
    addr, _, query = body.partition("?")
    out = {"address": addr.strip()}
    if query:
        for part in query.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                out[k.strip().lower()] = v.strip()
    return out


class SendTab(QWidget):
    tx_sent = pyqtSignal(object)

    def __init__(self, rpc, main_window):
        super().__init__()
        self.rpc = rpc
        self.main_window = main_window
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)

        form = QGroupBox("Send ODC")
        fl = QVBoxLayout(form)

        row = QHBoxLayout()
        row.addWidget(QLabel("From:"))
        self.sender_combo = QComboBox()
        row.addWidget(self.sender_combo, 1)
        fl.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("To:"))
        self.to_edit = QLineEdit()
        self.to_edit.setPlaceholderText("odc_...")
        row.addWidget(self.to_edit, 1)
        fl.addLayout(row)

        row = QHBoxLayout()
        row.addWidget(QLabel("Amount (ODC):"))
        self.amount_edit = QLineEdit()
        self.amount_edit.setPlaceholderText("e.g. 50")
        row.addWidget(self.amount_edit)
        row.addWidget(QLabel("Fee:"))
        self.fee_edit = QLineEdit("1")
        row.addWidget(self.fee_edit)
        fl.addLayout(row)

        btns = QHBoxLayout()
        self.send_btn = QPushButton("Send")
        self.send_btn.clicked.connect(self.do_send)
        paste_btn = QPushButton("Paste odc: URI")
        paste_btn.clicked.connect(self.paste_uri)
        btns.addWidget(self.send_btn)
        btns.addWidget(paste_btn)
        btns.addStretch(1)
        fl.addLayout(btns)

        self.status = QLabel("")
        fl.addWidget(self.status)
        layout.addWidget(form)

        recent = QGroupBox("Recent sends (this session)")
        rl = QVBoxLayout(recent)
        self.recent_list = QListWidget()
        rl.addWidget(self.recent_list)
        layout.addWidget(recent, 1)

        note = QLabel("Note: a transaction must fit in one block. If you see a 'too large for one transaction' error, split the amount into smaller sends and mine/confirm between them.")
        note.setWordWrap(True)
        note.setStyleSheet("color:#666;")
        layout.addWidget(note)

    def update_wallets(self, wallets):
        current = self.sender_combo.currentData()
        self.sender_combo.blockSignals(True)
        self.sender_combo.clear()
        for w in wallets or []:
            label = f"{w.get('name') or 'wallet'} ({w.get('balance')} ODC) - {w.get('address')}"
            self.sender_combo.addItem(label, w.get('address'))
        if current:
            for i in range(self.sender_combo.count()):
                if self.sender_combo.itemData(i) == current:
                    self.sender_combo.setCurrentIndex(i)
                    break
        self.sender_combo.blockSignals(False)

    def set_sender(self, address):
        for i in range(self.sender_combo.count()):
            if self.sender_combo.itemData(i) == address:
                self.sender_combo.setCurrentIndex(i)
                return

    def paste_uri(self):
        from PyQt6.QtWidgets import QApplication
        text = QApplication.clipboard().text() or ""
        parsed = _parse_odc_uri(text)
        if not parsed:
            QMessageBox.warning(self, "Invalid URI", "Clipboard does not contain a valid odc: URI.")
            return
        self.to_edit.setText(parsed.get("address", ""))
        if parsed.get("amount"):
            self.amount_edit.setText(str(parsed.get("amount")))
        self.status.setText("Filled from odc: URI.")

    def do_send(self):
        sender = self.sender_combo.currentData()
        recipient = self.to_edit.text().strip()
        try:
            amount = int(self.amount_edit.text().strip())
            fee = int(self.fee_edit.text().strip() or "0")
        except ValueError:
            QMessageBox.warning(self, "Invalid input", "Amount and fee must be integers.")
            return
        if not sender:
            QMessageBox.warning(self, "Missing sender", "Select a sender wallet.")
            return
        if not recipient.startswith("odc_"):
            QMessageBox.warning(self, "Invalid recipient", "Recipient must be an odc_ address.")
            return
        if amount <= 0 or fee < 0:
            QMessageBox.warning(self, "Invalid amount", "Amount must be > 0 and fee >= 0.")
            return
        if QMessageBox.question(self, "Confirm send", f"Send {amount} ODC (fee {fee}) to\n{recipient}?") != QMessageBox.StandardButton.Yes:
            return

        self.send_btn.setEnabled(False)
        self.status.setText("Checking / sending...")
        worker = Worker(self._send_with_preflight, sender, recipient, amount, fee)
        worker.signals.result.connect(self._sent_ok)
        worker.signals.error.connect(self._sent_err)
        worker.signals.finished.connect(lambda: self.send_btn.setEnabled(True))
        self.main_window.pool.start(worker)

    def _send_with_preflight(self, sender, recipient, amount, fee):
        # Best-effort local size preflight using node UTXOs.
        try:
            utxos = self.rpc.call("listunspent", {"address": sender}, timeout=10)
            needed = amount + fee
            selected = []
            total = 0
            for u in utxos:
                selected.append(u)
                total += int(u.get("value", 0))
                if total >= needed:
                    break
            if total >= needed:
                # inputs + recipient output + maybe change
                n_inputs = len(selected)
                n_outputs = 2 if total > needed else 1
                est_bytes = 10 + 148 * n_inputs + 34 * n_outputs
                # conservative block cap (matches config default; node enforces real one)
                block_max = 200000
                if est_bytes > block_max - 100:
                    raise ValueError(
                        f"This transaction needs ~{n_inputs} inputs (~{est_bytes} bytes). "
                        f"Block limit is {block_max} bytes. Reduce the amount or send in smaller chunks."
                    )
        except ValueError:
            raise
        except Exception:
            # Preflight is best-effort; node will still validate.
            pass
        return self.rpc.send(sender, recipient, amount, fee)

    def _sent_ok(self, res):
        txid = res.get("txid")
        self.status.setText(f"Sent. txid={txid} (pending confirmation)")
        self.recent_list.insertItem(0, f"pending  {res.get('amount')} ODC -> {res.get('recipient')}  fee={res.get('fee')}  txid={txid}")
        self.tx_sent.emit(res)

    def _sent_err(self, err):
        self.status.setText("Send failed.")
        QMessageBox.warning(self, "Send failed", err)
