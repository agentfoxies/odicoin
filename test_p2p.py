import asyncio
import json
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.p2p import Node

CONFIG = json.loads(Path("config.json").read_text())


async def main():
    tmp = Path(tempfile.mkdtemp())
    a_chain = Blockchain(CONFIG)
    b_chain = Blockchain(CONFIG)
    assert a_chain.chain[0].hash == b_chain.chain[0].hash, "genesis mismatch"

    a_node = Node(a_chain, port=18333, chain_path=str(tmp / "a.json"))
    b_node = Node(b_chain, port=18334, peers=[("127.0.0.1", 18333)],
                  chain_path=str(tmp / "b.json"))

    a_task = asyncio.create_task(a_node.start())
    await asyncio.sleep(0.2)
    b_task = asyncio.create_task(b_node.start())
    await asyncio.sleep(0.8)

    # A mines, manually broadcast (bypass file watcher for speed)
    block = a_chain.mine()
    await a_node.broadcast({"type": "inv", "kind": "block",
                            "hashes": [block.hash]})
    await asyncio.sleep(1.0)

    print("A height:", len(a_chain.chain))
    print("B height:", len(b_chain.chain))
    assert len(b_chain.chain) == len(a_chain.chain)
    assert b_chain.chain[-1].hash == a_chain.chain[-1].hash
    assert len(b_chain.blocks_by_hash) >= len(a_chain.chain)
    print("OK: chains match")

    a_task.cancel()
    b_task.cancel()


asyncio.run(main())
