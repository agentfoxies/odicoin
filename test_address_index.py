"""Address-index consistency tests."""
import json
from pathlib import Path
from coin.core import Blockchain

CONFIG = json.loads(Path("config.json").read_text())


def _index_matches(chain):
    derived = {}
    for txid, outs in chain.unspent.items():
        for o in outs:
            if o is None:
                continue
            derived.setdefault(o["address"], set()).add((txid, o["vout"]))
    return derived == chain.address_index


def main():
    chain = Blockchain(CONFIG)
    assert _index_matches(chain), "index wrong right after genesis"

    for _ in range(5):
        chain.mine()
    assert _index_matches(chain), "index wrong after mining"

    miner = chain.get_wallet(name="miner")
    bob = chain.create_wallet(name="bob")

    chain.create_transaction(miner.address, bob.address, 100, fee=5)
    chain.mine()
    assert chain.get_balance(bob.address) == 100
    assert _index_matches(chain), "index wrong after send+mine"

    # force a full rebuild and confirm nothing changed
    snapshot = {a: set(v) for a, v in chain.address_index.items()}
    chain._rebuild_address_index()
    assert snapshot == chain.address_index, "rebuild produced a different index"

    print("OK: address_index consistent with unspent through genesis/mine/send")


if __name__ == "__main__":
    main()
