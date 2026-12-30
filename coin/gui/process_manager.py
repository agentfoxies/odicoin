"""Spawn and manage Tor + Odicoin node child processes for the desktop app."""

from __future__ import annotations

import os
import shutil
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

from .data_dir import ensure_data_dir


class TorNotFoundError(RuntimeError):
    pass


def _is_port_free(port: int, host: str = "127.0.0.1") -> bool:
    s = socket.socket()
    try:
        s.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        s.close()


def pick_port(preferred: int) -> int:
    p = preferred
    for _ in range(50):
        if _is_port_free(p):
            return p
        p += 1
    return preferred


class ProcessManager:
    def __init__(self, data_dir: Path | None = None):
        self.data_dir = ensure_data_dir(data_dir)
        self.tor_proc: subprocess.Popen | None = None
        self.node_proc: subprocess.Popen | None = None
        self.node_port = 8333
        self.rpc_port = 8433

    def locate_tor(self) -> str:
        # Bundled location (PyInstaller)
        meipass = getattr(sys, "_MEIPASS", None)
        candidates = []
        if meipass:
            exe = "tor.exe" if os.name == "nt" else "tor"
            candidates.append(Path(meipass) / "tor" / exe)
        which = shutil.which("tor")
        if which:
            candidates.append(Path(which))
        for c in candidates:
            if c and Path(c).exists():
                return str(c)
        raise TorNotFoundError(
            "Install Tor Expert Bundle from torproject.org, or use Wallet mode (no Tor needed for non-onion seeds)."
        )

    def write_torrc(self) -> Path:
        tor_dir = self.data_dir / "tor"
        hs_dir = tor_dir / "hs"
        data_dir = tor_dir / "data"
        log_file = self.data_dir / "logs" / "tor.log"
        for p in (hs_dir, data_dir, log_file.parent):
            p.mkdir(parents=True, exist_ok=True)
        # Tor requires strict perms on HS dir on unix; best effort.
        try:
            os.chmod(hs_dir, 0o700)
        except Exception:
            pass
        torrc = tor_dir / "torrc"
        torrc.write_text(
            "\n".join([
                f"DataDirectory {data_dir}",
                f"HiddenServiceDir {hs_dir}",
                "HiddenServicePort 8333 127.0.0.1:8333",
                "SocksPort 9050",
                f"Log notice file {log_file}",
                "",
            ]),
            encoding="utf-8",
        )
        return torrc

    def start_tor(self) -> subprocess.Popen:
        tor_bin = self.locate_tor()
        torrc = self.write_torrc()
        log_path = self.data_dir / "logs" / "tor-stdout.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_f = open(log_path, "ab")
        self.tor_proc = subprocess.Popen([tor_bin, "-f", str(torrc)], stdout=log_f, stderr=subprocess.STDOUT)
        self._tor_log_file = log_f
        return self.tor_proc

    def read_onion_from_hs(self, timeout: float = 0) -> str | None:
        hostname = self.data_dir / "tor" / "hs" / "hostname"
        deadline = time.time() + timeout
        while True:
            if hostname.exists():
                value = hostname.read_text(encoding="utf-8").strip()
                if value:
                    return value
            if timeout <= 0 or time.time() >= deadline:
                return None
            time.sleep(0.5)

    def build_node_args(self, seed_mode: bool, peer_list: list[str] | None = None, wallet_password: str | None = None):
        self.node_port = pick_port(8333)
        self.rpc_port = pick_port(8433 if self.node_port == 8333 else self.node_port + 100)
        args = [sys.executable, "-m", "coin", "serve",
                "--port", str(self.node_port),
                "--rpc-port", str(self.rpc_port)]
        if seed_mode:
            args += ["--tor", str(self.data_dir / "tor" / "hs")]
        peers = [p for p in (peer_list or []) if p]
        if peers:
            args += ["--peer", ",".join(peers)]
        return args

    def start_node(self, seed_mode: bool, peer_list: list[str] | None = None, wallet_password: str | None = None) -> subprocess.Popen:
        args = self.build_node_args(seed_mode=seed_mode, peer_list=peer_list, wallet_password=wallet_password)
        env = os.environ.copy()
        if wallet_password:
            env["ODC_WALLET_PASSWORD"] = wallet_password
        log_path = self.data_dir / "logs" / "node.log"
        log_f = open(log_path, "ab")
        self.node_proc = subprocess.Popen(args, stdout=log_f, stderr=subprocess.STDOUT, env=env, cwd=str(self.data_dir))
        self._node_log_file = log_f
        return self.node_proc

    def wait_for_rpc(self, timeout: float = 30.0) -> bool:
        deadline = time.time() + timeout
        from ..rpc import rpc_call
        while time.time() < deadline:
            try:
                rpc_call("127.0.0.1", self.rpc_port, "getinfo", timeout=2)
                return True
            except Exception:
                time.sleep(0.5)
        return False

    def stop_all(self):
        for proc_name in ("node_proc", "tor_proc"):
            proc = getattr(self, proc_name)
            if proc is None:
                continue
            try:
                proc.terminate()
            except Exception:
                pass
        for proc_name in ("node_proc", "tor_proc"):
            proc = getattr(self, proc_name)
            if proc is None:
                continue
            try:
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        for f in ("_node_log_file", "_tor_log_file"):
            fh = getattr(self, f, None)
            if fh:
                try:
                    fh.close()
                except Exception:
                    pass
