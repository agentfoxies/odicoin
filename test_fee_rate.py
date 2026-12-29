"""Fee-per-byte prioritization test.

Constructs two pending txs where absolute fee and fee rate disagree:
  small: 1 input, 2 outputs, fee 10  -> rate ~ 0.044
  big:   3 inputs, 2 outputs, fee 15 -> rate ~ 0.029
Absolute-fee sort would mine `big` first; fee-rate sort mines `small` first.
"""
import json
from pathlib import Path
from coin.core import Blockchain

CONFIG = json.loads(Path("config.json").read_text())


def main():
    chain = Blockchain(CONFIG)
    for _ in range(10):
        chain.mine()   # miner accumulates spendable rewards (10 * 50)
    miner = chain.get_wallet(name="miner")

    # sender with 3 separate UTXOs (100 each)
    sender = chain.create_wallet(name="sender")
    for _ in range(3):
        chain.create_transaction(miner.address, sender.address, 100, fee=0)
        chain.mine()

    # small_sender with a single 100 UTXO
    small_sender = chain.create_wallet(name="small_sender")
    chain.create_transaction(miner.address, small_sender.address, 100, fee=0)
    chain.mine()

    recipient = chain.create_wallet(name="recipient")

    # small tx: 1 input, 2 outputs (recipient 50 + change ~40), fee 10
    small_tx = chain.create_transaction(small_sender.address, recipient.address, 50, fee=10)
    # big tx: 3 inputs, 2 outputs (recipient 250 + change ~35), fee 15
    big_tx = chain.create_transaction(sender.address, recipient.address, 250, fee=15)

    assert small_tx.byte_size() == 10 + 148 * 1 + 34 * 2
    assert big_tx.byte_size() == 10 + 148 * 3 + 34 * 2
    assert big_tx.fee > small_tx.fee, "absolute: big wins"
    assert small_tx.fee_rate() > big_tx.fee_rate(), "rate: small wins"

    block = chain.mine()
    order = block.transactions[:-1]          # exclude coinbase
    assert small_tx in order and big_tx in order
    assert order.index(small_tx) < order.index(big_tx), \
        "fee-rate ordering: small should be mined before big"
    print("OK: fee-rate sorting (small tx mined before larger-fee big tx)")


if __name__ == "__main__":
    main()
