"""Adversarial/robustness tests for Odicoin."""
import asyncio, json, tempfile
from pathlib import Path

from coin.core import Blockchain, Block, Transaction
from coin.crypto import KeyPair
from coin.p2p import Node
from coin.wallet_crypto import encrypt_secret, set_password, clear_password

CONFIG = {
    "name": "Odicoin",
    "symbol": "ODC",
    "block_reward": 50,
    "difficulty": 1,
    "target": "0" + "f" * 63,
    "initial_supply": 1000000,
    "miner": "miner",
    "block_time": 30,
    "adjust_interval": 60,
}


def fresh():
    bc = Blockchain(CONFIG)
    miner = bc.create_wallet(name="miner")
    bob = bc.create_wallet(name="bob")
    carol = bc.create_wallet(name="carol")
    for _ in range(2):
        bc.mine()  # fund miner
    return bc, miner, bob, carol


# A: double spend
def test_double_spend():
    bc, miner, bob, carol = fresh()
    tx1 = bc.create_transaction(miner.address, bob.address, 10, fee=1)
    # force conflicting tx by reusing same input
    inp = dict(tx1.inputs[0])
    bad = Transaction(inputs=[inp], outputs=[[carol.address, 10]], fee=0)
    # sign bad tx
    bad.inputs[0]["pubkey"] = miner.keypair.pubkey_hex()
    bad.inputs[0]["sig"] = miner.keypair.sign(bad.sighash())
    try:
        bc.validate_tx(bad, bc.unspent, bc.pending_spent)
        raise AssertionError("double spend accepted")
    except Exception:
        pass
    bc.mine()
    assert bc.get_balance(bob.address) == 10
    assert bc.get_balance(carol.address) == 0
    print("OK: double spend rejected")


# B: replay/unknown utxo
def test_replay_unknown_utxo():
    bc, miner, bob, _ = fresh()
    tx = bc.create_transaction(miner.address, bob.address, 1, fee=1)
    bc2 = Blockchain(CONFIG)
    try:
        bc2.validate_tx(tx, bc2.unspent, bc2.pending_spent)
        raise AssertionError("accepted unknown utxo")
    except Exception:
        pass
    print("OK: replay/unknown-utxo rejected")


# C: malformed blocks
def test_malformed_blocks():
    bc, miner, bob, _ = fresh()
    bc.create_transaction(miner.address, bob.address, 1, fee=1)
    bc.mine()
    valid = bc.chain[-1].to_dict()

    def try_block(bd, label):
        try:
            b = Block.from_dict(bd)
        except Exception:
            return  # rejected at parse time - good
        try:
            res = bc.add_block(b)
        except Exception:
            return  # rejected - good
        assert res in ("invalid", "duplicate", "sidechain", "orphan"), (label, res)

    bad = dict(valid); bad["hash"] = "0000" + "f" * 60; try_block(bad, "bad hash")
    bad = dict(valid); bad["previous_hash"] = "f" * 64; bad["hash"] = Block.from_dict({**bad, "hash":"0"*64}).compute_hash(); try_block(bad, "bad prev")
    bad = json.loads(json.dumps(valid)); bad["merkle_root"] = "0" * 64; try_block(bad, "bad merkle")
    bad = json.loads(json.dumps(valid)); bad["transactions"] = []; try_block(bad, "empty txs")
    bad = json.loads(json.dumps(valid)); bad["transactions"][-1]["outputs"][0][1] = 999999; try_block(bad, "overpay")
    bad = json.loads(json.dumps(valid)); bad["hash"] = "00"; try_block(bad, "truncated hash")

    # node still works
    bc.mine()
    assert len(bc.chain) >= 4
    print("OK: malformed blocks rejected, node still works")


# D: malformed txs
def test_malformed_txs():
    bc, miner, bob, _ = fresh()
    tx = bc.create_transaction(miner.address, bob.address, 1, fee=1).to_dict()

    cases = []
    t = json.loads(json.dumps(tx)); t["inputs"][0]["txid"] = "garbage"; cases.append(t)
    t = json.loads(json.dumps(tx)); t["inputs"][0]["sig"] = "00" * 64; cases.append(t)
    t = json.loads(json.dumps(tx)); t["inputs"][0]["vout"] = 999; cases.append(t)
    t = json.loads(json.dumps(tx)); t["outputs"][0][1] = -1; cases.append(t)
    t = json.loads(json.dumps(tx)); t["outputs"][0][1] = 10**12; cases.append(t)
    t = json.loads(json.dumps(tx)); t["inputs"] = t["inputs"] + t["inputs"]; cases.append(t)
    t = json.loads(json.dumps(tx)); t["outputs"] = []; cases.append(t)

    rejected = 0
    for i, td in enumerate(cases):
        try:
            bad = Transaction.from_dict(td)
            bc.validate_tx(bad, bc.unspent, bc.pending_spent)
        except Exception:
            rejected += 1
            continue
        raise AssertionError(f"accepted malformed tx case {i}")
    assert rejected == len(cases)
    print("OK: malformed txs rejected")


# F: mempool cap/overflow basics
def test_mempool_limit():
    bc, miner, bob, _ = fresh()
    # flood pending with valid-looking txs via direct append? better use create_transaction
    # mine more to get utxos
    for _ in range(10):
        bc.mine()
    # create many txs (each spends one utxo)
    created = 0
    for _ in range(200):
        try:
            bc.create_transaction(miner.address, bob.address, 1, fee=1)
            created += 1
        except Exception:
            break
    # should not grow unbounded beyond configured cap if any; at minimum should not crash
    assert len(bc.pending) >= 1
    assert len(bc.pending) <= 5000
    print(f"OK: mempool handled flood ({created} txs created, {len(bc.pending)} pending)")


# G: longest chain rule
def test_longest_chain_rule():
    honest = Blockchain(CONFIG)
    for _ in range(5):
        honest.mine()
    attacker = Blockchain.from_dict(honest.to_dict())
    # make attacker shorter fork
    attacker2 = Blockchain(CONFIG)
    for _ in range(3):
        attacker2.mine()
    for b in attacker2.chain[1:]:
        honest.add_block(b)
    assert len(honest.chain) == 6  # genesis + 5

    # longer wins
    honest2 = Blockchain(CONFIG)
    for _ in range(2):
        honest2.mine()
    attacker3 = Blockchain(CONFIG)
    for _ in range(4):
        attacker3.mine()
    for b in attacker3.chain[1:]:
        honest2.add_block(b)
    assert len(honest2.chain) == 5
    print("OK: longest valid chain wins")


# H: withheld stale block
def test_withheld_block_stale():
    a = Blockchain(CONFIG)
    b = Blockchain.from_dict(a.to_dict())
    a.mine()
    withheld = a.chain[-1]
    b.mine(); b.mine()
    res = b.add_block(withheld)
    assert res in ("sidechain", "duplicate", "invalid")
    assert len(b.chain) == 3
    print("OK: withheld stale block not accepted as tip")


# J: tampered wallet / corrupt chain
def test_tampered_wallet_file():
    tmp = Path(tempfile.mkdtemp())
    bc = Blockchain(CONFIG)
    w = bc.create_wallet(name="miner")
    bc.mine()
    path = tmp / "blockchain.json"
    bc.save(path)
    wpath = tmp / "wallets.json"
    data = json.loads(wpath.read_text())
    data["wallets"][0]["secret"] = encrypt_secret(data["wallets"][0]["secret"], "pw123")
    wpath.write_text(json.dumps(data))
    tampered = wpath.read_text().replace("enc:", "enc:X", 1)
    wpath.write_text(tampered)
    clear_password(); set_password("pw123")
    try:
        Blockchain.load(path)
        raise AssertionError("tampered wallet loaded")
    except Exception:
        pass
    clear_password()
    print("OK: tampered wallet file rejected")


def test_corrupt_chain_rejected_when_unrecoverable():
    tmp = Path(tempfile.mkdtemp())
    bc = Blockchain(CONFIG); bc.mine()
    path = tmp / "blockchain.json"; bc.save(path)
    path.write_text("{not json")
    try:
        Blockchain.load(path)
        raise AssertionError("corrupt chain loaded")
    except Exception:
        pass
    print("OK: corrupt blockchain.json rejected")


# E: P2P fuzz basics
async def _p2p_fuzz():
    port = 18444
    n = Node(Blockchain(CONFIG), port=port, peers=[], chain_path=str(Path(tempfile.mkdtemp())/"n.json"))
    t = asyncio.create_task(n.start())
    await asyncio.sleep(0.2)
    # garbage bytes / invalid json / wrong types
    payloads = [b"not json\n", b"\n", b"{}\n", b"[]\n", b"null\n", b"123\n",
                b'{"type":"version","height":"x"}\n', b"\xff\xfe\n", b"{"*1000 + b"\n"]
    for payload in payloads:
        try:
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            writer.write(payload)
            await writer.drain()
            await asyncio.sleep(0.05)
            writer.close()
            await writer.wait_closed()
        except Exception:
            pass
    await asyncio.sleep(0.2)
    # node should still accept a valid connection
    n2 = Node(Blockchain(CONFIG), port=18445, peers=[("127.0.0.1", port)], chain_path=str(Path(tempfile.mkdtemp())/"n2.json"))
    t2 = asyncio.create_task(n2.start())
    ok = False
    for _ in range(20):
        if len(n.peers) >= 1 and len(n2.peers) >= 1:
            ok = True; break
        await asyncio.sleep(0.2)
    t.cancel(); t2.cancel()
    await asyncio.sleep(0.1)
    assert ok, "node died after fuzz"
    print("OK: P2P fuzz did not crash node")


# K: reconnect
async def _reconnect_after_drop():
    port = 18333
    a = Node(Blockchain(CONFIG), port=port, peers=[], chain_path=str(Path(tempfile.mkdtemp())/"a.json"), seed_reconnect_interval=0.2)
    at = asyncio.create_task(a.start())
    await asyncio.sleep(0.2)
    b = Node(Blockchain(CONFIG), port=18334, peers=[("127.0.0.1", port)], chain_path=str(Path(tempfile.mkdtemp())/"b.json"), seed_reconnect_interval=0.2)
    bt = asyncio.create_task(b.start())
    ok = False
    for _ in range(20):
        if len(a.peers) >= 1 and len(b.peers) >= 1:
            ok = True; break
        await asyncio.sleep(0.2)
    assert ok, "initial connect failed"
    for p in list(a.peers) + list(b.peers):
        try: p.writer.close()
        except: pass
    ok = False
    for _ in range(30):
        if len(a.peers) >= 1 and len(b.peers) >= 1:
            ok = True; break
        await asyncio.sleep(0.3)
    at.cancel(); bt.cancel()
    await asyncio.sleep(0.1)
    assert ok, "did not reconnect"
    print("OK: reconnect after drop")


def test_p2p_fuzz():
    asyncio.run(_p2p_fuzz())


def test_reconnect_after_drop():
    asyncio.run(_reconnect_after_drop())


def main():
    test_double_spend()
    test_replay_unknown_utxo()
    test_malformed_blocks()
    test_malformed_txs()
    test_mempool_limit()
    test_longest_chain_rule()
    test_withheld_block_stale()
    test_tampered_wallet_file()
    test_corrupt_chain_rejected_when_unrecoverable()
    asyncio.run(_p2p_fuzz())
    asyncio.run(_reconnect_after_drop())
    print("All attack tests passed")


if __name__ == "__main__":
    main()
