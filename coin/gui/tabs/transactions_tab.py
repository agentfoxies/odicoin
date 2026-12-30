from __future__ import annotations

from datetime import datetime

from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QPushButton,
    QTableWidget, QTableWidgetItem, QTextEdit,
)

from ..worker import Worker


def _fmt_time(ts):
    if not ts:
        return ""
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(ts)


class TransactionsTab(QWidget):
    def __init__(self, rpc, main_window):
        super().__init__()
        self.rpc = rpc
        self.main_window = main_window
        self._address = None
        self._rows = []
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("Filter:"))
        self.filter_combo = QComboBox()
        self.filter_combo.addItems(["All", "Sent", "Received", "Pending"])
        self.filter_combo.currentIndexChanged.connect(self._render_rows)
        top.addWidget(self.filter_combo)
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh)
        top.addWidget(refresh)
        top.addStretch(1)
        layout.addLayout(top)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Time", "Type", "Amount", "To/From", "Txid", "Conf"])
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.cellClicked.connect(self._show_detail)
        layout.addWidget(self.table, 3)

        layout.addWidget(QLabel("Details"))
        self.detail = QTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 1)

    def set_address(self, address):
        self._address = address

    def refresh(self):
        addr = self._address
        worker = Worker(self.rpc.listtransactions, addr, 200)
        worker.signals.result.connect(self._set_rows)
        worker.signals.error.connect(lambda e: self.detail.setPlainText(f"Error loading transactions:\n{e}"))
        self.main_window.pool.start(worker)

    def _set_rows(self, rows):
        self._rows = rows or []
        self._render_rows()

    def _render_rows(self):
        filt = self.filter_combo.currentText().lower()
        rows = []
        for r in self._rows:
            direction = (r.get("direction") or "").lower()
            pending = bool(r.get("pending"))
            if filt == "pending" and not pending:
                continue
            if filt == "sent" and direction != "sent":
                continue
            if filt == "received" and direction != "received":
                continue
            rows.append(r)

        self.table.setRowCount(len(rows))
        for i, r in enumerate(rows):
            ts = _fmt_time(r.get("timestamp"))
            direction = r.get("direction", "")
            if r.get("pending"):
                direction = f"{direction} (pending)"
            amount = r.get("received") or r.get("sent") or 0
            outputs = r.get("outputs") or []
            tofrom = ""
            if r.get("direction") == "received" and outputs:
                tofrom = outputs[0][0]
            elif outputs:
                # first output not obvious; show first recipient
                tofrom = outputs[0][0]
            txid = r.get("txid") or ""
            conf = r.get("confirmations", 0)
            vals = [ts, direction, str(amount), tofrom, txid[:16] + ("..." if len(txid) > 16 else ""), str(conf)]
            for c, v in enumerate(vals):
                self.table.setItem(i, c, QTableWidgetItem(v))
        self._visible_rows = rows

    def _show_detail(self, row, _col):
        rows = getattr(self, "_visible_rows", [])
        if row < 0 or row >= len(rows):
            return
        r = rows[row]
        lines = [
            f"Txid: {r.get('txid')}",
            f"Height: {r.get('height')}",
            f"Confirmations: {r.get('confirmations')}",
            f"Pending: {r.get('pending')}",
            f"Direction: {r.get('direction')}",
            f"Received: {r.get('received')}  Sent: {r.get('sent')}  Fee: {r.get('fee')}",
            "",
            "Outputs:",
        ]
        for a, v in r.get("outputs", []):
            lines.append(f"  {a}  {v}")
        lines.append("")
        lines.append(f"Inputs: {len(r.get('inputs') or [])}")
        self.detail.setPlainText("\n".join(lines))
