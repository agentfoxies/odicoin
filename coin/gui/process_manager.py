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
        self.tor_socks_port = 9050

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

    def write_torrc(self, socks_port: int = 9050) -> Path:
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
                f"SocksPort 127.0.0.1:{socks_port}",
                f"Log notice file {log_file}",
                "",
            ]),
            encoding="utf-8",
        )
        return torrc

    def _port_open(self, host='127.0.0.1', port=9050, timeout=0.5) -> bool:
        s = socket.socket()
        s.settimeout(timeout)
        try:
            s.connect((host, port))
            return True
        except Exception:
            return False
        finally:
            s.close()

    def _popen_kwargs(self):
        kwargs = {}
        if os.name == "nt":
            # Prevent console window popups from child processes in frozen GUI app.
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        return kwargs

    def start_tor(self, seed_mode: bool = False) -> subprocess.Popen | None:
        # Wallet mode: reuse an existing Tor SOCKS proxy if present.
        if not seed_mode and self._port_open('127.0.0.1', 9050):
            self.tor_socks_port = 9050
            return None

        # Seed mode (or no existing Tor): start our own Tor instance.
        socks_port = 9050
        if self._port_open('127.0.0.1', socks_port):
            # Avoid conflict with an already-running system Tor.
            socks_port = pick_port(19050)
        self.tor_socks_port = socks_port

        tor_bin = self.locate_tor()
        torrc = self.write_torrc(socks_port=socks_port)
        log_path = self.data_dir / "logs" / "tor-stdout.log"
        log_path.parent.mkdir(parents=True, exist_ok=True)
        log_f = open(log_path, "ab")
        self.tor_proc = subprocess.Popen(
            [tor_bin, "-f", str(torrc)],
            stdout=log_f, stderr=subprocess.STDOUT,
            **self._popen_kwargs(),
        )
        self._tor_log_file = log_f
        return self.tor_proc

    def load_seed_peers(self) -> list[str]:
        import re
        def _accept(tok: str) -> bool:
            tok = tok.strip().strip("`'\"")
            if not tok or " " in tok:
                return False
            # onion host:port
            m = re.fullmatch(r"[a-z2-7]{16,56}\.onion:(\d{2,5})", tok)
            if m:
                port = int(m.group(1))
                return 1 <= port <= 65535
            # plain host:port (conservative)
            m = re.fullmatch(r"[A-Za-z0-9.\-]+:(\d{2,5})", tok)
            if m:
                host = tok.rsplit(":", 1)[0].lower()
                if host in {"host", "example.com", "seed1.onion", "seed2.onion", "seed3.onion"}:
                    return False
                if host.startswith("seed") and host.endswith(".onion"):
                    return False
                port = int(m.group(1))
                return 1 <= port <= 65535
            return False

        def _extract(text: str) -> list[str]:
            found = []
            for raw in text.replace(",", " ").split():
                tok = raw.strip().strip("`'\"()[]{}")
                if _accept(tok):
                    found.append(tok.strip("`'\""))
            return found

        peers = []
        # 1) explicit env
        env = os.environ.get("ODC_PEERS", "").strip()
        if env:
            peers.extend(_extract(env.replace("\\n", " ")))

        # 2) seeds.txt in data dir
        seeds_txt = self.data_dir / "seeds.txt"
        if seeds_txt.exists():
            peers.extend(_extract(seeds_txt.read_text(encoding="utf-8", errors="ignore")))

        # 3) also merge bundled/source SEEDS.md (shipped bootstrap seeds)
        candidates = []
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            candidates.append(Path(meipass) / "SEEDS.md")
        candidates.append(Path(__file__).resolve().parents[2] / "SEEDS.md")
        for seeds_md in candidates:
            if seeds_md.exists():
                peers.extend(_extract(seeds_md.read_text(encoding="utf-8", errors="ignore")))

        # de-dupe, preserve order
        out = []
        seen = set()
        for p in peers:
            if p not in seen:
                seen.add(p)
                out.append(p)
        return out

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
        frozen = bool(getattr(sys, "frozen", False))
        if frozen:
            # Packaged launcher handles --internal-node
            args = [sys.executable, "--internal-node", "serve",
                    "--port", str(self.node_port),
                    "--rpc-port", str(self.rpc_port)]
        else:
            args = [sys.executable, "-m", "coin", "serve",
                    "--port", str(self.node_port),
                    "--rpc-port", str(self.rpc_port)]
        chain_path = self.data_dir / "blockchain.json"
        args += ["--file", str(chain_path)]
        if seed_mode:
            args += ["--tor", str(self.data_dir / "tor" / "hs")]
        # Tor SOCKS proxy for outbound .onion dialing (wallet mode or seed mode)
        tor_proxy = os.environ.get("ODC_TOR_PROXY", f"127.0.0.1:{self.tor_socks_port}")
        if tor_proxy:
            args += ["--tor-proxy", tor_proxy]
        peers = [p for p in (peer_list or []) if p]
        if peers:
            args += ["--peer", ",".join(peers)]
        return args

    def start_node(self, seed_mode: bool, peer_list: list[str] | None = None, wallet_password: str | None = None) -> subprocess.Popen:
        args = self.build_node_args(seed_mode=seed_mode, peer_list=peer_list, wallet_password=wallet_password)
        env = os.environ.copy()
        env["ODC_DATA_DIR"] = str(self.data_dir)
        if wallet_password:
            env["ODC_WALLET_PASSWORD"] = wallet_password
        log_path = self.data_dir / "logs" / "node.log"
        log_f = open(log_path, "ab")
        self.node_proc = subprocess.Popen(
            args, stdout=log_f, stderr=subprocess.STDOUT, env=env, cwd=str(self.data_dir),
            **self._popen_kwargs(),
        )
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
