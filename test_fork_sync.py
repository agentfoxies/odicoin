"""Divergent-fork header sync test.

Node B mined its own short chain from genesis (so it shares no block with A
except genesis). When B connects to A with a taller chain, B must follow A's
headers from genesis, download A's blocks, reorg onto A's chain and match its
tip and UTXO state.

This is the "Windows laptop stuck on its own fork" scenario.
"""
import asyncio, json, tempfile
from pathlib import Path
from coin.core import Blockchain
from coin.p2p import Node

CONFIG = json.loads(Path("config.json").read_text())


async def main():
    tmp = Path(tempfile.mkdtemp())
    a = Blockchain(CONFIG)
    b = Blockchain(CONFIG)
    assert a.chain[0].hash == b.chain[0].hash, "genesis mismatch"

    for _ in range(12):
        a.mine()
    for _ in range(3):
        b.mine()
    assert a.chain[1].hash != b.chain[1].hash, "chains should diverge at block 1"
    assert b.chain[1].hash not in a.blocks_by_hash

    a_node = Node(a, port=18633, chain_path=str(tmp / "a.json"))
    b_node = Node(b, port=18634, peers=[("127.0.0.1", 18633)],
                  chain_path=str(tmp / "b.json"))

    at = asyncio.create_task(a_node.start())
    await asyncio.sleep(0.2)
    bt = asyncio.create_task(b_node.start())

    for _ in range(100):
        await asyncio.sleep(0.1)
        if len(b.chain) == len(a.chain) and b.chain[-1].hash == a.chain[-1].hash:
            break

    assert len(b.chain) == len(a.chain) == 13, (len(a.chain), len(b.chain))
    assert b.chain[-1].hash == a.chain[-1].hash, "B did not reorg onto A's fork"
    assert b.unspent == a.unspent, "UTXO state differs after fork sync"
    assert b.chain[1].hash == a.chain[1].hash, "B must adopt A's chain from block 1"

    # Also verify the persisted chain file reached the same tip (final save
    # happens when sync catches up).
    disk = Blockchain.from_dict(json.loads((tmp / "b.json").read_text()))
    assert len(disk.chain) == 13 and disk.chain[-1].hash == a.chain[-1].hash

    print(f"OK: divergent fork — B reorged from height 4 to {len(b.chain)}")
    at.cancel(); bt.cancel()


asyncio.run(main())
