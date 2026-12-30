"""Block size limit + mempool eviction tests."""
import json
from pathlib import Path
from coin.core import Blockchain

CONFIG = json.loads(Path("config.json").read_text())


def main():
    # --- block size limit: fill mempool, mine, confirm block ≤ cap ---------
    # cap fits a couple of 1-in/2-out txs (~226B each) but not 10
    cfg = dict(CONFIG, block_max_bytes=600, mempool_max_txs=500)
    chain = Blockchain(cfg)
    for _ in range(12):
        chain.mine()   # fund miner with enough block rewards
    miner = chain.get_wallet(name="miner")

    # 10 senders, each with a single 50-coin UTXO (1 input to spend later)
    senders = []
    for i in range(10):
        s = chain.create_wallet(name=f"s{i}")
        chain.create_transaction(miner.address, s.address, 50, fee=0)
        chain.mine()
        senders.append(s)

    recipient = chain.create_wallet(name="recipient")
    for i, s in enumerate(senders):
        chain.create_transaction(s.address, recipient.address, 20, fee=10 + i)

    assert len(chain.pending) == 10
    block = chain.mine()

    body = sum(tx.byte_size() for tx in block.transactions) + 10
    assert body <= 600, f"block over cap: {body}"
    # Some txs must have been skipped (10 txs * ~226 bytes each won't fit in 600)
    mined = len(block.transactions) - 1        # exclude coinbase
    assert 0 < mined < 10, f"expected partial block, got {mined} txs"
    assert len(chain.pending) == 10 - mined, "leftover pending should stay"
    print(f"OK: block limit — mined {mined}/10 txs, {len(chain.pending)} still pending, body={body}")

    # --- mempool eviction: full mempool rejects low-fee, evicts lowest -----
    cfg2 = dict(CONFIG, mempool_max_txs=3, block_max_bytes=1_000_000)
    chain2 = Blockchain(cfg2)
    for _ in range(6):
        chain2.mine()
    miner2 = chain2.get_wallet(name="miner")

    s = chain2.create_wallet(name="sender")
    for _ in range(4):
        chain2.create_transaction(miner2.address, s.address, 100, fee=0)
        chain2.mine()

    r = chain2.create_wallet(name="r")
    # three txs to fill the mempool (fees 1, 5, 10)
    chain2.create_transaction(s.address, r.address, 10, fee=1)
    chain2.create_transaction(s.address, r.address, 10, fee=5)
    chain2.create_transaction(s.address, r.address, 10, fee=10)
    assert len(chain2.pending) == 3, chain2.pending

    # fee 0 → below worst (fee 1) → rejected
    try:
        chain2.create_transaction(s.address, r.address, 10, fee=0)
        raise SystemExit("FAIL: low-fee tx should have been rejected")
    except ValueError as e:
        print("OK: low-fee rejected when mempool full:", e)
    assert len(chain2.pending) == 3

    # fee 20 → above worst (fee 1) → admitted, fee-1 tx evicted
    chain2.create_transaction(s.address, r.address, 10, fee=20)
    assert len(chain2.pending) == 3, "mempool should stay at cap"
    fees = sorted(tx.fee for tx in chain2.pending)
    assert 1 not in fees, f"fee-1 tx should have been evicted; got {fees}"
    assert 20 in fees, f"fee-20 tx should be in; got {fees}"
    print(f"OK: eviction — fees now {fees}")

    # --- oversized send: rejected before signing, never enters mempool -----
    # block_max_bytes=600 allows at most 3 inputs per transaction.
    cfg3 = dict(CONFIG, block_max_bytes=600)
    chain3 = Blockchain(cfg3)
    for _ in range(6):
        chain3.mine()
    miner3 = chain3.get_wallet(name="miner")
    big = chain3.create_wallet(name="big")
    # give 'big' four separate 50-ODC coinbases (spends need 4 inputs)
    for _ in range(4):
        chain3.create_transaction(miner3.address, big.address, 50, fee=0)
        chain3.mine()
    assert len(chain3.address_index[big.address]) == 4
    try:
        chain3.create_transaction(big.address, recipient.address, 200, fee=0)
        raise SystemExit("FAIL: oversized send should have been rejected")
    except ValueError as e:
        assert "too large for one transaction" in str(e), e
        print("OK: oversized send rejected before signing:", e)
    assert len(chain3.pending) == 0
    # the same transaction built another way is rejected by validation too
    tx = chain3.create_transaction(miner3.address, big.address, 50, fee=0)
    chain3.pending.clear()
    chain3.pending_spent.clear()
    tx.inputs = []
    # craft a 4-input tx directly from 'big' UTXOs
    from coin.core import Transaction
    utxos = sorted(chain3.address_index[big.address])
    kp = big.keypair
    inputs = [{"txid": tid, "vout": vout, "pubkey": kp.pubkey_hex(), "sig": ""}
              for (tid, vout) in utxos[:4]]
    raw = Transaction(inputs, [(recipient.address, 199)], fee=1)
    sh = raw.sighash()
    for inp in raw.inputs:
        inp["sig"] = kp.sign(sh)
    try:
        chain3.validate_tx(raw, chain3.unspent, commit=False)
        raise SystemExit("FAIL: oversized tx should fail validation")
    except ValueError as e:
        assert "transaction too large" in str(e), e
        print("OK: oversized tx rejected by validate_tx:", e)

    print("OK: all block-limit / eviction tests passed")


if __name__ == "__main__":
    main()
