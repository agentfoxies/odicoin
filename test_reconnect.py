"""Seed-peer reconnect test: a node retries its seed peers on its own.

Covers the "both laptops show 0 peers" failure after the Mac node (the seed)
restarts or the connection drops: B starts while A is down, then A comes up;
later A is restarted, and B must reconnect and sync new blocks without
anyone restarting B.
"""
import asyncio
import json
import socket
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.p2p import Node
from coin.rpc import rpc_call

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

    # B is configured with A as its seed, but A is not running yet.
    b = Node(Blockchain(CONFIG), port=free_port(),
             peers=[("127.0.0.1", port_a)],
             chain_path=str(tmp / "b.json"),
             seed_reconnect_interval=0.3, seed_connect_timeout=2)
    b_task = asyncio.create_task(b.start())
    await asyncio.sleep(0.8)
    assert b.peers == [], "B should have no peer while A is down"

    # A appears later (e.g. the Mac starts after Windows).
    a = Node(Blockchain(CONFIG), port=port_a, peers=(),
             chain_path=str(tmp / "a.json"), rpc_port=free_port())
    a_task = asyncio.create_task(a.start())
    assert await wait_until(lambda: len(a.peers) == 1 and len(b.peers) == 1), \
        "B did not connect to A after A started"
    print("OK: B connected to A that started late")

    # A restarts (simulates clicking Odicoin / a node restart on the Mac):
    # stop its server and close its peer connections like process exit would.
    for p in list(a.peers):
        p.writer.close()
    a_task.cancel()
    try:
        await a_task
    except asyncio.CancelledError:
        pass
    assert await wait_until(lambda: len(b.peers) == 0), \
        "B did not notice A going away"

    port_rpc_a2 = free_port()
    a2 = Node(Blockchain(CONFIG), port=port_a, peers=(),
              chain_path=str(tmp / "a2.json"), rpc_port=port_rpc_a2)
    a2_task = asyncio.create_task(a2.start())
    assert await wait_until(lambda: len(a2.peers) == 1 and len(b.peers) == 1), \
        "B did not reconnect after A restarted"
    print("OK: B reconnected by itself after A restarted")

    # ...and the reconnected peer still syncs new blocks.
    block = await asyncio.to_thread(rpc_call, "127.0.0.1", port_rpc_a2, "mine")
    assert block["index"] == 1
    assert await wait_until(lambda: len(b.chain.chain) == 2), \
        "B did not sync the block mined after reconnect"
    assert b.chain.chain[-1].hash == a2.chain.chain[-1].hash
    print("OK: B synced block 1 from A after reconnecting")

    for task in (a2_task, b_task):
        task.cancel()
    await asyncio.sleep(0.1)
    print("All reconnect tests passed")


asyncio.run(main())
