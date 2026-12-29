"""Mempool expiry tests: stale pending txs are dropped and their inputs
become spendable again."""
import time

import json
from pathlib import Path

from coin.core import Blockchain

CONFIG = json.loads(Path("config.json").read_text())


def main():
    cfg = dict(CONFIG, mempool_ttl_seconds=60)
    chain = Blockchain(cfg)
    for _ in range(20):
        chain.mine()

    miner = chain.get_wallet(name="miner")
    bob = chain.create_wallet(name="bob")
    alice = chain.create_wallet(name="alice")

    chain.create_transaction(miner.address, bob.address, 100, fee=0)
    chain.mine()
    assert chain.get_balance(bob.address) == 100

    tx = chain.create_transaction(bob.address, alice.address, 100, fee=0)
    tid = tx.txid()
    assert len(chain.pending) == 1 and chain.pending_spent

    # fresh tx is NOT expired
    assert chain.expire_pending() == []
    assert len(chain.pending) == 1

    # backdate it past the TTL -> dropped, claim released, funds spendable
    chain.pending_added_at[tid] = time.time() - 120
    dropped = chain.expire_pending()
    assert dropped == [tid], dropped
    assert chain.pending == [] and chain.pending_spent == set()
    assert chain.get_balance(bob.address) == 100, "confirmed funds must be intact"

    # the same UTXO can be spent again (no phantom double-spend block)
    chain.create_transaction(bob.address, alice.address, 100, fee=0)
    chain.mine()
    assert chain.get_balance(alice.address) == 100

    print("OK: mempool expiry passed")


if __name__ == "__main__":
    main()
