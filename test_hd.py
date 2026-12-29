"""HD derivation tests."""
import json
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.crypto import KeyPair
from coin.hd import derive_child_private, derive_child_public, derive_child_address
from coin.payments import InvoiceStore, invoice_status

CONFIG = json.loads(Path("config.json").read_text())


def test_derivation_consistency():
    kp = KeyPair.generate()
    for i in range(10):
        child_secret = derive_child_private(kp.secret_hex(), i)
        child_kp = KeyPair.from_secret(child_secret)
        assert child_kp.address() == derive_child_address(kp.pubkey_hex(), i), f"index {i}"
    print("OK: private/public derivation match for 10 indices")


def test_unique_addresses():
    tmp = Path(tempfile.mkdtemp())
    kp = KeyPair.generate()
    store = InvoiceStore(
        tmp / "invoices.json",
        merchant_address=kp.address(),
        merchant_pubkey_hex=kp.pubkey_hex(),
        hd_state_path=tmp / "hd_state.json",
    )
    a = store.create(amount=10)
    b = store.create(amount=20)
    c = store.create(amount=30)
    assert len({a.address, b.address, c.address}) == 3
    assert (a.index, b.index, c.index) == (0, 1, 2)
    print("OK: 3 invoices -> 3 unique addresses (indices 0,1,2)")


def test_sweep():
    from coin.core import Wallet
    tmp = Path(tempfile.mkdtemp())
    chain = Blockchain(CONFIG); chain.mine()
    miner = chain.get_wallet(name="miner")
    kp = KeyPair.generate()
    store = InvoiceStore(
        tmp / "invoices.json",
        merchant_address=kp.address(),
        merchant_pubkey_hex=kp.pubkey_hex(),
        hd_state_path=tmp / "hd_state.json",
    )
    inv = store.create(amount=25)
    chain.create_transaction(miner.address, inv.address, 25, fee=1)
    chain.mine()
    assert invoice_status(chain, inv)["status"] == "paid"

    child_secret = derive_child_private(kp.secret_hex(), inv.index)
    child_kp = KeyPair.from_secret(child_secret)
    assert child_kp.address() == inv.address

    balance = chain.get_balance(inv.address)
    assert balance == 25
    chain.wallets[inv.address] = Wallet(KeyPair.from_secret(child_secret), name="tmp")
    try:
        chain.create_transaction(inv.address, kp.address(), balance - 1, fee=1)
        chain.mine()
    finally:
        chain.wallets.pop(inv.address, None)

    assert chain.get_balance(inv.address) == 0
    assert chain.get_balance(kp.address()) == 24
    print("OK: swept 24 ODC from invoice address to master wallet")


if __name__ == "__main__":
    test_derivation_consistency()
    test_unique_addresses()
    test_sweep()
    print("\nAll HD tests passed")
