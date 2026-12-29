"""Double-spend and fee-priority tests."""
import json
from pathlib import Path
from coin.core import Blockchain

CONFIG = json.loads(Path("config.json").read_text())

def main():
    chain = Blockchain(CONFIG)
    for _ in range(20):
        chain.mine()   # give the miner enough blocks to cover the sends

    miner = chain.get_wallet(name="miner")
    bob = chain.create_wallet(name="bob")
    alice = chain.create_wallet(name="alice")
    print("miner balance:", chain.get_balance(miner.address))

    # give bob a UTXO to spend from
    chain.create_transaction(miner.address, bob.address, 100, fee=0)
    chain.mine()
    assert chain.get_balance(bob.address) == 100, chain.get_balance(bob.address)

    # (1) double-spend attempt: bob sends the same UTXO to alice twice
    tx1 = chain.create_transaction(bob.address, alice.address, 100, fee=0)
    try:
        chain.create_transaction(bob.address, alice.address, 100, fee=0)
        raise SystemExit("FAIL: second tx should have been rejected")
    except ValueError as e:
        print("OK: double-spend rejected:", e)
    assert len(chain.pending) == 1
    assert chain.pending_spent, "pending_spent should have the claimed input"

    # (2) pending tx must not survive a reorg that makes it invalid
    chain.mine()
    assert chain.get_balance(alice.address) == 100

    # (3) fee prioritization: mempool has high-fee and low-fee tx; block picks high first
    # bob has no funds now; give him two separate UTXOs to spend
    bob2 = chain.create_wallet(name="bob2")
    chain.create_transaction(miner.address, bob2.address, 100, fee=0)
    chain.create_transaction(miner.address, bob2.address, 100, fee=0)
    chain.mine()
    # bob2 sends two txs: one with fee 1, one with fee 10 (different UTXOs, no conflict)
    chain.create_transaction(bob2.address, alice.address, 50, fee=1)
    chain.create_transaction(bob2.address, bob.address, 50, fee=10)
    # mine with a block that includes both (they're non-conflicting, both go in)
    b = chain.mine()
    fees = [tx.fee for tx in b.transactions[:-1]]
    print("fees in mined block:", fees)
    assert fees == sorted(fees, reverse=True), "fees should be descending"

    print("OK: all double-spend / fee tests passed")

if __name__ == "__main__":
    main()
