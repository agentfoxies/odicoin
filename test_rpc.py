"""RPC mining test: mine through a node's RPC (no file watcher), and a
second peer syncs the block from the inv broadcast."""
import asyncio
import pytest
import json
import socket
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.p2p import Node
from coin.rpc import rpc_call

CONFIG = json.loads(Path("config.json").read_text())


async def main():
    tmp = Path(tempfile.mkdtemp())
    a = Blockchain(CONFIG)
    b = Blockchain(CONFIG)
    assert a.chain[0].hash == b.chain[0].hash, "genesis mismatch"

    a_node = Node(a, port=18633, peers=(), chain_path=str(tmp / "a.json"),
                  rpc_port=18443)
    b_node = Node(b, port=18634, peers=[("127.0.0.1", 18633)],
                  chain_path=str(tmp / "b.json"))

    a_task = asyncio.create_task(a_node.start())
    await asyncio.sleep(0.2)
    b_task = asyncio.create_task(b_node.start())
    await asyncio.sleep(0.8)

    # --- getinfo via RPC ---
    info = await asyncio.to_thread(rpc_call, "127.0.0.1", 18443, "getinfo")
    print("getinfo:", info)
    assert info["height"] == len(a.chain) == 1
    miner = a._get_miner_wallet()

    # --- mine via RPC (sync client in a thread) ---
    block = await asyncio.to_thread(rpc_call, "127.0.0.1", 18443, "mine")
    print("rpc mined block %d hash=%s" % (block["index"], block["hash"][:16]))
    assert len(a.chain) == 2
    assert a.chain[-1].hash == block["hash"]

    # balance reflects the coinbase, read back over RPC
    bal = await asyncio.to_thread(rpc_call, "127.0.0.1", 18443, "getbalance",
                                  {"address": miner.address})
    assert bal == a.block_reward, bal

    # --- B learns the block from the inv broadcast, no file watching ---
    await asyncio.sleep(1.0)
    assert len(b.chain) == len(a.chain) == 2, (len(b.chain), len(a.chain))
    assert b.chain[-1].hash == a.chain[-1].hash

    a_task.cancel()
    b_task.cancel()
    print("OK: RPC mine synced node B without the file watcher")


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


@pytest.mark.asyncio
async def test_large_submitrawtx():
    """A payment that gathers many small UTXOs produces a >64 KiB JSON RPC
    request. The RPC reader must accept it instead of closing the connection
    with no response (which the web UI showed as a JSONDecodeError)."""
    tmp = Path(tempfile.mkdtemp())
    chain = Blockchain(CONFIG)
    for _ in range(210):
        chain.mine()
    path = tmp / "big.json"
    chain.save(path)
    miner = chain.get_wallet(name="miner")
    tx_source = Blockchain.from_dict(json.loads(path.read_text()))
    node_chain = Blockchain.from_dict(json.loads(path.read_text()))

    p2p_port, rpc_port = free_port(), free_port()
    node = Node(node_chain, port=p2p_port, peers=(), chain_path=str(path),
                rpc_port=rpc_port)
    task = asyncio.create_task(node.start())
    await asyncio.sleep(0.4)

    tx = tx_source.create_transaction(miner.address, "odc_large_tx_recipient",
                                      10000, fee=1)
    payload = json.dumps({"method": "submitrawtx", "params": {"tx": tx.to_dict()}})
    assert len(tx.inputs) > 150, len(tx.inputs)
    assert len(payload.encode()) > 65536, len(payload.encode())

    tid = await asyncio.to_thread(
        rpc_call, "127.0.0.1", rpc_port, "submitrawtx", {"tx": tx.to_dict()})
    assert tid == tx.txid()
    info = await asyncio.to_thread(rpc_call, "127.0.0.1", rpc_port, "getinfo")
    assert info["pending"] == 1, info
    task.cancel()
    print("OK: large submitrawtx accepted (%d inputs, %d KiB JSON)"
          % (len(tx.inputs), len(payload.encode()) // 1024))


if __name__ == "__main__":
    asyncio.run(main())
    asyncio.run(test_large_submitrawtx())
