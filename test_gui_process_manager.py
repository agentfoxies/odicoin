"""Process manager tests (mocked + small real smoke)."""
import os
import tempfile
from pathlib import Path
from unittest.mock import patch, MagicMock

from coin.gui.process_manager import ProcessManager, pick_port


def test_pick_port():
    p = pick_port(54321)
    assert isinstance(p, int) and p > 0


def test_build_node_args_seed():
    tmp = Path(tempfile.mkdtemp())
    pm = ProcessManager(tmp)
    args = pm.build_node_args(seed_mode=True, peer_list=["a.onion:8333", "b.onion:8333"], wallet_password=None)
    s = " ".join(args)
    assert "-m coin serve" in s
    assert "--tor" in s
    assert "--peer a.onion:8333,b.onion:8333" in s
    assert str(pm.rpc_port) in s
    assert "--file" in s
    assert "blockchain.json" in s


def test_write_torrc():
    tmp = Path(tempfile.mkdtemp())
    pm = ProcessManager(tmp)
    torrc = pm.write_torrc()
    text = torrc.read_text()
    assert "HiddenServiceDir" in text
    assert "HiddenServicePort 8333 127.0.0.1:8333" in text
    assert "SocksPort 127.0.0.1:9050" in text
    assert "tor.log" in text


def test_start_tor_missing():
    tmp = Path(tempfile.mkdtemp())
    pm = ProcessManager(tmp)
    with patch("coin.gui.process_manager.shutil.which", return_value=None),          patch.object(ProcessManager, "_port_open", return_value=False):
        try:
            pm.start_tor()
            raise SystemExit("FAIL: should have raised")
        except Exception as e:
            assert "Tor" in str(e) or "tor" in str(e)


def test_real_wallet_node_smoke():
    # Real process smoke: start node, wait for RPC, stop.
    tmp = Path(tempfile.mkdtemp())
    pm = ProcessManager(tmp)
    # copy config so node can load
    import shutil
    shutil.copy2(Path("config.json"), tmp / "config.json")
    pm.start_node(seed_mode=False, peer_list=[], wallet_password=None)
    try:
        ok = pm.wait_for_rpc(timeout=20)
        assert ok, "node RPC did not become ready"
    finally:
        pm.stop_all()
    # after stop, port should be free (best effort)
    import socket
    s = socket.socket(); s.settimeout(0.2)
    try:
        s.connect(("127.0.0.1", pm.rpc_port))
        # if connect succeeds, server still up (bad)
        raise SystemExit("FAIL: RPC port still accepting after stop")
    except Exception:
        pass
    finally:
        s.close()
    print("OK: process manager real node smoke passed")


if __name__ == "__main__":
    test_pick_port()
    test_build_node_args_seed()
    test_write_torrc()
    test_start_tor_missing()
    test_real_wallet_node_smoke()
    print("OK: process manager tests passed")
