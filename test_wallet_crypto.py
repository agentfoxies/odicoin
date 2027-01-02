"""Wallet secret encryption tests."""
import json
import os
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.wallet_crypto import encrypt_secret, decrypt_secret, is_encrypted, set_password, clear_password

CONFIG = json.loads(Path("config.json").read_text())


def run(*args, cwd, env=None):
    r = subprocess.run([sys.executable, "-m", "coin", *args], cwd=cwd, env=env,
                       capture_output=True, text=True)
    return r


def main():
    # --- crypto roundtrip ---
    secret = "00" * 32
    enc = encrypt_secret(secret, "correct horse battery staple")
    assert is_encrypted(enc)
    assert enc != secret
    assert decrypt_secret(enc, "correct horse battery staple") == secret
    try:
        decrypt_secret(enc, "wrong-password")
        raise SystemExit("FAIL: wrong password should raise")
    except ValueError as e:
        assert "wrong wallet password" in str(e).lower() or "wrong" in str(e).lower(), e
    # plaintext passthrough
    assert decrypt_secret(secret, None) == secret
    assert not is_encrypted(secret)
    print("OK: encrypt/decrypt roundtrip + wrong password + plaintext passthrough")

    # --- encrypted wallet can still send/mine/receive (in-memory, password set) ---
    clear_password()
    chain = Blockchain(CONFIG)
    miner = chain.create_wallet(name="miner")
    alice = chain.create_wallet(name="alice")
    for _ in range(2):
        chain.mine()  # funds miner
    # encrypt the secrets in-memory (simulate loaded encrypted)
    set_password("pw123")
    miner.secret = encrypt_secret(miner.keypair.secret_hex(), "pw123")
    alice.secret = encrypt_secret(alice.keypair.secret_hex(), "pw123")
    # keypairs are still in memory (already unlocked) — can sign
    chain.create_transaction(miner.address, alice.address, 10, fee=1)
    chain.mine()
    assert chain.get_balance(alice.address) == 10
    clear_password()
    print("OK: encrypted wallet object can send/mine/receive when unlocked")

    # --- load encrypted chain without password: balances visible, send blocked ---
    tmp = Path(tempfile.mkdtemp())
    chain_path = tmp / "blockchain.json"
    clear_password()
    chain2 = Blockchain(CONFIG)
    miner2 = chain2.create_wallet(name="miner")
    bob = chain2.create_wallet(name="bob")
    for _ in range(2):
        chain2.mine()
    # save plaintext then encrypt on disk
    chain2.save(chain_path)
    wallets_path = chain_path.with_name("wallets.json")
    data = json.loads(wallets_path.read_text())
    for w in data["wallets"]:
        w["secret"] = encrypt_secret(w["secret"], "s3cret")
    wallets_path.write_text(json.dumps(data, indent=2))
    # confirm all secrets encrypted
    data2 = json.loads(wallets_path.read_text())
    assert all(is_encrypted(w["secret"]) for w in data2["wallets"])
    assert all(w["secret"].startswith("enc:") for w in data2["wallets"])
    # blockchain.json should not contain wallet secrets
    chain_data = json.loads(chain_path.read_text())
    assert chain_data.get("wallets") == []
    print("OK: secrets on disk start with enc:")

    # load without password
    clear_password()
    loaded = Blockchain.load(chain_path)
    # addresses unchanged, balances visible
    assert loaded.get_balance(miner2.address) > 0
    assert loaded.get_balance(bob.address) >= 0
    names = {w.name for w in loaded.wallets.values()}
    assert "miner" in names and "bob" in names
    # but sending should fail clearly
    try:
        loaded.create_transaction(miner2.address, bob.address, 1, fee=0)
        raise SystemExit("FAIL: send should fail when wallet locked")
    except ValueError as e:
        msg = str(e).lower()
        assert "encrypted" in msg and ("password" in msg or "decrypt" in msg), e
    print("OK: locked encrypted wallet shows balances but cannot send")

    # wrong password on load
    clear_password()
    set_password("wrong")
    try:
        Blockchain.load(chain_path)
        raise SystemExit("FAIL: wrong password should fail load")
    except ValueError as e:
        assert "wrong" in str(e).lower(), e
    clear_password()
    print("OK: wrong password gives clear error")

    # load with correct password can send
    set_password("s3cret")
    loaded2 = Blockchain.load(chain_path)
    loaded2.create_transaction(miner2.address, bob.address, 1, fee=0)
    loaded2.mine()
    assert loaded2.get_balance(bob.address) == 1
    clear_password()
    print("OK: correct password unlocks wallet for send/mine")

    # --- CLI: encrypt, list, send with password file, decrypt ---
    cli_tmp = Path(tempfile.mkdtemp())
    env = os.environ.copy()
    # create a chain with a miner wallet
    r = run("wallet", "new", "--name", "miner", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run("wallet", "new", "--name", "alice", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    # mine some funds (local mine needs no secret)
    r = run("mine", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    r = run("mine", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr

    # encrypt
    pwfile = cli_tmp / "pw.txt"
    pwfile.write_text("testpass\n")
    r = run("wallet", "encrypt", "--file", "chain.json", "--wallet-password-file", str(pwfile), cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    wallets_file = cli_tmp / "wallets.json"
    chain_file = cli_tmp / "chain.json"
    if wallets_file.exists():
        data = json.loads(wallets_file.read_text())
    else:
        data = json.loads(chain_file.read_text())
    assert all(w["secret"].startswith("enc:") for w in data["wallets"])
    # addresses unchanged and visible
    addrs = [w["address"] for w in data["wallets"]]
    assert all(a.startswith("odc_") for a in addrs)
    # chain file should not contain secrets
    chain_data = json.loads(chain_file.read_text())
    assert chain_data.get("wallets") == []
    print("OK: CLI encrypt writes enc: secrets")

    # list still shows balances (no password needed)
    r = run("wallet", "list", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "balance=" in r.stdout
    assert addrs[0][:10] in r.stdout
    print("OK: wallet list works on encrypted file (no password)")

    # send without password fails clearly
    miner_addr = [w["address"] for w in data["wallets"] if w.get("name") == "miner"][0]
    alice_addr = [w["address"] for w in data["wallets"] if w.get("name") == "alice"][0]
    r = run("send", miner_addr, alice_addr, "1", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode != 0
    combined = (r.stdout + r.stderr).lower()
    assert "encrypted" in combined or "password" in combined or "decrypt" in combined, combined
    print("OK: send without password errors clearly")

    # send with password file works
    r = run("send", miner_addr, alice_addr, "1", "--file", "chain.json",
            "--wallet-password-file", str(pwfile), cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    print("OK: send works with --wallet-password-file")

    # wrong password fails clearly
    badpw = cli_tmp / "bad.txt"
    badpw.write_text("wrong\n")
    r = run("send", miner_addr, alice_addr, "1", "--file", "chain.json",
            "--wallet-password-file", str(badpw), cwd=cli_tmp, env=env)
    assert r.returncode != 0
    combined = (r.stdout + r.stderr).lower()
    assert "wrong" in combined or "password" in combined, combined
    print("OK: wrong password gives clear CLI error")

    # decrypt
    r = run("wallet", "decrypt", "--file", "chain.json", "--wallet-password-file", str(pwfile), cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    wallets_file = cli_tmp / "wallets.json"
    chain_file = cli_tmp / "chain.json"
    if wallets_file.exists():
        data = json.loads(wallets_file.read_text())
    else:
        data = json.loads(chain_file.read_text())
    assert all(not w["secret"].startswith("enc:") for w in data["wallets"])
    print("OK: CLI decrypt restores plaintext secrets")

    # backwards compat: plaintext chain still works
    clear_password()
    r = run("wallet", "list", "--file", "chain.json", cwd=cli_tmp, env=env)
    assert r.returncode == 0, r.stdout + r.stderr
    print("OK: plaintext chain still works after decrypt")

    print("All wallet crypto tests passed")


if __name__ == "__main__":
    main()
