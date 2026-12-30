"""GUI/RPC send validation: oversized/invalid sends rejected cleanly."""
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
    chain = Blockchain(CONFIG)
    # give miner funds
    for _ in range(2):
        chain.mine()
    n = Node(chain, port=free_port(), peers=(), chain_path=str(tmp / "chain.json"), rpc_port=rpc_port)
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

    miner = next(w for w in await asyncio.to_thread(c.listwallets) if w["name"] == "miner")
    alice = await asyncio.to_thread(c.createwallet, "alice")

    # normal send works
    res = await asyncio.to_thread(c.send, miner["address"], alice["address"], 10, 1)
    assert "txid" in res
    state = await asyncio.to_thread(c.getstate)
    assert state["info"]["pending"] == 1

    # invalid recipient rejected
    try:
        await asyncio.to_thread(c.send, miner["address"], "not_an_address", 1, 0)
        raise SystemExit("FAIL: bad recipient should fail")
    except Exception as e:
        msg = str(e).lower()
        assert "unknown" in msg or "invalid" in msg or "odc_" in msg or "address" in msg

    # overspend rejected
    try:
        await asyncio.to_thread(c.send, miner["address"], alice["address"], 999999999, 0)
        raise SystemExit("FAIL: overspend should fail")
    except Exception as e:
        msg = str(e).lower()
        assert "insufficient" in msg or "too large" in msg or "amount" in msg

    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    print("OK: GUI send validation test passed")


asyncio.run(main())
