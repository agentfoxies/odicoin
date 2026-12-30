"""GUI RPC client smoke test (no Qt window)."""
import asyncio
import json
import socket
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.p2p import Node
from coin.gui.rpc_client import RpcClient

CONFIG = json.loads(Path("config.json").read_text())


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


async def main():
    tmp = Path(tempfile.mkdtemp())
    rpc_port = free_port()
    n = Node(Blockchain(CONFIG), port=free_port(), peers=(), chain_path=str(tmp / "chain.json"), rpc_port=rpc_port)
    task = asyncio.create_task(n.start())
    c = RpcClient("127.0.0.1", rpc_port)
    # wait for RPC
    ready = False
    for _ in range(100):
        try:
            await asyncio.to_thread(c.call, "getinfo", None, 1)
            ready = True
            break
        except Exception:
            await asyncio.sleep(0.1)
    if not ready:
        task.cancel()
        raise SystemExit("RPC did not start")

    state = await asyncio.to_thread(c.getstate)
    assert state["info"]["height"] >= 1
    assert isinstance(state["wallets"], list)

    w = await asyncio.to_thread(c.createwallet, "gui-test")
    assert w["name"] == "gui-test"
    assert w["address"].startswith("odc_")

    # mine funds
    for _ in range(2):
        await asyncio.to_thread(c.mine)
    state2 = await asyncio.to_thread(c.getstate)
    wallets = {x["name"]: x for x in state2["wallets"]}
    assert wallets["miner"]["balance"] > 0

    peers = await asyncio.to_thread(c.getpeers)
    assert isinstance(peers, list)

    txs = await asyncio.to_thread(c.listtransactions)
    assert isinstance(txs, list)

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    print("OK: GUI RPC client smoke test passed")


asyncio.run(main())
