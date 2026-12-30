"""First-run wizard (native Qt)."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog, QWizard, QWizardPage, QVBoxLayout, QLabel, QRadioButton,
    QPushButton, QHBoxLayout, QFileDialog, QLineEdit, QCheckBox, QMessageBox,
)

from .data_dir import ensure_data_dir, default_chain_path, detect_import_candidates


class WelcomePage(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Welcome to Odicoin")
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Welcome to Odicoin — a proof-of-work cryptocurrency."))
        layout.addWidget(QLabel("This wizard will prepare your local data directory and wallet."))
        layout.addWidget(QLabel("Odicoin is experimental software. Do not use money you cannot afford to lose."))


class ImportPage(QWizardPage):
    def __init__(self, data_dir: Path):
        super().__init__()
        self.data_dir = data_dir
        self.selected_path: Path | None = None
        self.setTitle("Import existing blockchain?")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("You can start fresh or import an existing blockchain.json."))

        self.skip_radio = QRadioButton("Skip (start fresh)")
        self.skip_radio.setChecked(True)
        v.addWidget(self.skip_radio)

        self.import_radio = QRadioButton("Import existing blockchain.json")
        v.addWidget(self.import_radio)

        row = QHBoxLayout()
        self.path_edit = QLineEdit()
        self.path_edit.setPlaceholderText("Choose blockchain.json...")
        browse = QPushButton("Choose file…")
        browse.clicked.connect(self._browse)
        row.addWidget(self.path_edit)
        row.addWidget(browse)
        v.addLayout(row)

        for cand in detect_import_candidates():
            btn = QPushButton(f"Use detected: {cand}")
            btn.clicked.connect(lambda _, p=cand: self._use_detected(p))
            v.addWidget(btn)

        self.import_radio.toggled.connect(lambda checked: self.path_edit.setEnabled(True))

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose blockchain.json", str(Path.home()), "JSON files (*.json);;All files (*)")
        if path:
            self.path_edit.setText(path)
            self.import_radio.setChecked(True)

    def _use_detected(self, path: Path):
        self.path_edit.setText(str(path))
        self.import_radio.setChecked(True)

    def validatePage(self):
        if not self.import_radio.isChecked():
            self.selected_path = None
            return True
        p = Path(self.path_edit.text().strip()).expanduser()
        if not p.exists() or not p.is_file():
            QMessageBox.warning(self, "Import failed", "Selected blockchain.json was not found.")
            return False
        self.selected_path = p
        return True


class PasswordPage(QWizardPage):
    def __init__(self):
        super().__init__()
        self.setTitle("Wallet password (optional)")
        v = QVBoxLayout(self)
        v.addWidget(QLabel("Optional: set a wallet password for encryption-at-rest."))
        v.addWidget(QLabel("Leave blank to skip for now (you can encrypt later with `coin wallet encrypt`)."))
        self.pw1 = QLineEdit()
        self.pw1.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw1.setPlaceholderText("Password (optional)")
        self.pw2 = QLineEdit()
        self.pw2.setEchoMode(QLineEdit.EchoMode.Password)
        self.pw2.setPlaceholderText("Confirm password")
        v.addWidget(self.pw1)
        v.addWidget(self.pw2)

    def password(self) -> str | None:
        p = self.pw1.text()
        return p or None

    def validatePage(self):
        p1 = self.pw1.text()
        p2 = self.pw2.text()
        if p1 != p2:
            QMessageBox.warning(self, "Password mismatch", "Passwords do not match.")
            return False
        return True


class ModePage(QWizardPage):
    def __init__(self, seed_mode: bool):
        super().__init__()
        self.setTitle("Ready")
        v = QVBoxLayout(self)
        if seed_mode:
            v.addWidget(QLabel("Seed mode: Tor will be started and a hidden-service onion address will be created."))
            v.addWidget(QLabel("Your .onion address will appear on the Overview screen after Tor starts."))
            v.addWidget(QLabel("Share it to be added to SEEDS.md."))
        else:
            v.addWidget(QLabel("Wallet mode: this app will connect to seeds from seeds.txt and sync the chain."))
            v.addWidget(QLabel("You can mine, send, receive, and view transactions from the desktop UI."))


class FirstRunWizard(QWizard):
    def __init__(self, data_dir: Path | None = None, seed_mode: bool = False):
        super().__init__()
        self.data_dir = ensure_data_dir(data_dir)
        self.seed_mode = seed_mode
        self.setWindowTitle("Odicoin Setup")
        self.import_page = ImportPage(self.data_dir)
        self.password_page = PasswordPage()
        self.addPage(WelcomePage())
        self.addPage(self.import_page)
        self.addPage(self.password_page)
        self.addPage(ModePage(seed_mode=seed_mode))

    def accept(self):
        # Apply import
        selected = self.import_page.selected_path
        dest = default_chain_path(self.data_dir)
        if selected and not dest.exists():
            shutil.copy2(selected, dest)
        pw = self.password_page.password()
        if pw:
            # Do not write password to disk. The launcher/process manager uses env.
            os.environ["ODC_WALLET_PASSWORD"] = pw
        super().accept()


def maybe_run_wizard(data_dir: Path | None = None, seed_mode: bool = False) -> bool:
    """Run wizard if needed. Returns True if app should continue."""
    if os.environ.get("ODC_SKIP_WIZARD") == "1":
        ensure_data_dir(data_dir)
        return True
    d = ensure_data_dir(data_dir)
    chain = d / "blockchain.json"
    if chain.exists():
        return True
    wiz = FirstRunWizard(data_dir=d, seed_mode=seed_mode)
    result = wiz.exec()
    return result == QDialog.DialogCode.Accepted
