"""Peer exchange (PEX): nodes learn other peers' addresses automatically."""
import asyncio
import json
import socket
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.p2p import Node

CONFIG = json.loads(Path("config.json").read_text())


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


async def wait_until(predicate, timeout=6.0, interval=0.05):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        if predicate():
            return True
        await asyncio.sleep(interval)
    return predicate()


async def main():
    tmp = Path(tempfile.mkdtemp())
    port_a = free_port()
    port_b = free_port()
    port_c = free_port()

    # A is a seed node.
    a = Node(Blockchain(CONFIG), port=port_a, peers=(), chain_path=str(tmp / "a.json"))
    a_task = asyncio.create_task(a.start())

    # B knows only A.
    b = Node(Blockchain(CONFIG), port=port_b, peers=[("127.0.0.1", port_a)],
             chain_path=str(tmp / "b.json"),
             seed_reconnect_interval=0.2, seed_connect_timeout=2)
    b_task = asyncio.create_task(b.start())

    assert await wait_until(lambda: len(a.peers) == 1 and len(b.peers) == 1), \
        "B did not connect to seed A"
    print("OK: B connected to A")

    # C knows only B. Through PEX it should learn A's address from B and connect.
    c = Node(Blockchain(CONFIG), port=port_c, peers=[("127.0.0.1", port_b)],
             chain_path=str(tmp / "c.json"),
             seed_reconnect_interval=0.2, seed_connect_timeout=2)
    c_task = asyncio.create_task(c.start())

    assert await wait_until(lambda: any(p.port == port_b for p in c.peers)), \
        "C did not connect to seed B"
    # C should learn A from B and connect to A (or at least know A).
    assert await wait_until(
        lambda: ("127.0.0.1", port_a) in c.known_peers and
                any(p.port == port_a for p in c.peers),
        timeout=8.0), \
        f"C did not discover/connect to A via PEX. known={list(c.known_peers.keys())} peers={[p.port for p in c.peers]}"
    print("OK: C learned A from B via PEX and connected")

    # Addresses are persisted for restart.
    peers_file = tmp / "peers.json"
    # flush: note once more to ensure file is written with current state
    c._save_known_peers()
    assert peers_file.exists()
    saved = json.loads(peers_file.read_text())
    addrs = {(r["host"], r["port"]) for r in saved}
    assert ("127.0.0.1", port_a) in addrs, (addrs, c.known_peers)
    assert ("127.0.0.1", port_b) in addrs, (addrs, c.known_peers)
    print("OK: discovered peers persisted to peers.json")

    for task in (a_task, b_task, c_task):
        task.cancel()
    await asyncio.sleep(0.1)
    print("All PEX tests passed")


asyncio.run(main())
