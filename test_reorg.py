"""Two-node reorg test.

Chain layout:
  genesis -> parent -> block_a          (node A, fork 1)
                     -> block_b          (node B, fork 2)
                     -> block_a -> block_a2  (node A extends, now longer)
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

    a_node = Node(a, port=18433, chain_path=str(tmp / "a.json"))
    b_node = Node(b, port=18434, peers=[("127.0.0.1", 18433)],
                  chain_path=str(tmp / "b.json"))

    a_task = asyncio.create_task(a_node.start())
    await asyncio.sleep(0.2)
    b_task = asyncio.create_task(b_node.start())
    await asyncio.sleep(0.8)

    # --- common parent -------------------------------------------------
    parent = a.mine()
    await a_node.broadcast({"type": "inv", "kind": "block",
                            "hashes": [parent.hash]})
    await asyncio.sleep(0.5)
    assert len(a.chain) == len(b.chain) == 2
    assert a.chain[-1].hash == b.chain[-1].hash == parent.hash

    # --- detach peers so the two nodes mine in isolation ---------------
    a_peers, b_peers = list(a_node.peers), list(b_node.peers)
    a_node.peers.clear()
    b_node.peers.clear()

    block_a = a.mine()   # A: genesis -> parent -> block_a
    block_b = b.mine()   # B: genesis -> parent -> block_b
    assert block_a.hash != block_b.hash
    assert a.chain[-1].hash == block_a.hash
    assert b.chain[-1].hash == block_b.hash

    # --- reattach ------------------------------------------------------
    a_node.peers[:] = a_peers
    b_node.peers[:] = b_peers

    # --- equal-length tie: B keeps its own block ----------------------
    await a_node.broadcast({"type": "inv", "kind": "block",
                            "hashes": [block_a.hash]})
    await asyncio.sleep(0.5)
    assert b.chain[-1].hash == block_b.hash, \
        "B should keep its own fork on an equal-length tie"
    assert len(b.chain) == 3
    assert block_a.hash in b.blocks_by_hash, \
        "sidechain block should be stored, not discarded"

    # --- A extends its fork -> strictly longer -> B must reorg ---------
    block_a2 = a.mine()
    await a_node.broadcast({"type": "inv", "kind": "block",
                            "hashes": [block_a2.hash]})
    await asyncio.sleep(0.8)

    assert len(b.chain) == len(a.chain) == 4, \
        f"heights diverged: a={len(a.chain)} b={len(b.chain)}"
    assert b.chain[-1].hash == block_a2.hash, "B did not reorg to A's tip"
    assert b.chain[-2].hash == block_a.hash, \
        "B's chain should contain A's first fork block"

    # UTXO state after reorg must match A's exactly
    assert b.unspent == a.unspent, "UTXO state differs after reorg"

    print("OK: equal-length tie kept local fork; longer chain triggered reorg")
    print(f"  A tip: {a.chain[-1].hash[:16]}  height={len(a.chain)}")
    print(f"  B tip: {b.chain[-1].hash[:16]}  height={len(b.chain)}")
    print(f"  reorged: {len(a.chain) - 1} blocks replayed on B")

    a_task.cancel()
    b_task.cancel()


asyncio.run(main())
