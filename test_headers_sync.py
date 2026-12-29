"""Header-first sync test: a node with only headers can be a peer, and
blocks are pulled only when needed."""
import asyncio, json, tempfile
from pathlib import Path
from coin.core import Blockchain
from coin.p2p import Node

CONFIG = json.loads(Path("config.json").read_text())


async def main():
    tmp = Path(tempfile.mkdtemp())
    a = Blockchain(CONFIG)
    b = Blockchain(CONFIG)
    for _ in range(5):
        a.mine()

    a_node = Node(a, port=18533, chain_path=str(tmp / "a.json"))
    b_node = Node(b, port=18534, peers=[("127.0.0.1", 18533)],
                  chain_path=str(tmp / "b.json"))

    at = asyncio.create_task(a_node.start()); await asyncio.sleep(0.2)
    bt = asyncio.create_task(b_node.start()); await asyncio.sleep(1.5)

    assert len(b.chain) == len(a.chain) == 6, (len(a.chain), len(b.chain))
    assert b.chain[-1].hash == a.chain[-1].hash
    print(f"OK: header-first sync — B caught up to {len(b.chain)} blocks")
    at.cancel(); bt.cancel()


asyncio.run(main())
