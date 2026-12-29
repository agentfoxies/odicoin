#!/usr/bin/env python3
"""Odicoin verify + trade tool.

Verify transactions/addresses/blocks from blockchain.json.
Log a real trade into TRADES.md and push it to GitHub.

Usage:
  python3 verify.py tx <txid>              look up a transaction
  python3 verify.py addr <address>         balance + history
  python3 verify.py block <hash>           look up a block
  python3 verify.py trade                  interactive trade logger (commits + pushes)
  python3 verify.py trade --no-push        log trade locally, skip git push (for PRs)
  python3 verify.py sync                   git pull latest
"""

import json
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent
CHAIN_FILE = BASE / "blockchain.json"
TRADES_FILE = BASE / "TRADES.md"


def load_chain():
    if not CHAIN_FILE.exists():
        print(f"error: {CHAIN_FILE} not found")
        print("Run `python3 -m coin serve` or `python3 -m coin mine` first.")
        sys.exit(1)
    sys.path.insert(0, str(BASE))
    from coin.core import Blockchain
    try:
        return Blockchain.from_dict(json.loads(CHAIN_FILE.read_text()))
    except Exception as e:
        print(f"error: could not load chain: {e}")
        sys.exit(1)


def _ts(t):
    return time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(t)) + " UTC"


def cmd_tx(chain, txid):
    for b in chain.chain:
        for tx in b.transactions:
            if tx.txid() == txid or tx.txid().startswith(txid):
                confs = len(chain.chain) - b.index
                print(f"tx      {tx.txid()}")
                print(f"block   {b.index}  {b.hash}")
                print(f"time    {_ts(b.timestamp)}")
                print(f"confs   {confs}")
                print(f"fee     {tx.fee} ODC")
                print()
                print("inputs:")
                for inp in tx.inputs:
                    print(f"  {inp['txid'][:16]}...:{inp['vout']}")
                print("outputs:")
                for i, (addr, val) in enumerate(tx.outputs):
                    print(f"  vout {i}: {val} ODC  ->  {addr}")
                return
    print(f"tx {txid} not found in chain")


def cmd_addr(chain, addr):
    balance = chain.get_balance(addr)
    received = 0
    rows = []
    for b in chain.chain:
        for tx in b.transactions:
            for i, (a, v) in enumerate(tx.outputs):
                if a == addr:
                    received += v
                    rows.append((b.index, v, tx.txid()[:16]))
    print(f"address  {addr}")
    print(f"balance  {balance} ODC")
    print(f"received {received} ODC")
    if rows:
        print()
        print("history (last 20):")
        for blk, v, tid in rows[-20:]:
            print(f"  block {blk:>6}  +{v:<12}  tx {tid}")


def cmd_block(chain, h):
    for b in chain.chain:
        if b.hash == h or b.hash.startswith(h):
            print(f"block   {b.index}")
            print(f"hash    {b.hash}")
            print(f"time    {_ts(b.timestamp)}")
            print(f"nonce   {b.nonce}")
            print(f"txs     {len(b.transactions)}")
            print(f"merkle  {b.merkle_root}")
            print()
            for tx in b.transactions:
                print(f"  {tx.txid()[:16]}  fee={tx.fee}")
            return
    print(f"block {h} not found")


def git(*args):
    r = subprocess.run(["git"] + list(args), cwd=BASE, capture_output=True, text=True)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def cmd_sync():
    code, out, err = git("pull")
    if code != 0:
        print(f"git pull failed: {err}")
        sys.exit(1)
    print(out or "already up to date")


def cmd_trade(chain, no_push=False):
    print("Log a new trade (Ctrl-C to abort)\n")

    def ask(prompt, default=None):
        d = f" [{default}]" if default else ""
        v = input(f"{prompt}{d}: ").strip()
        return v or default

    date = ask("date (YYYY-MM-DD)", time.strftime("%Y-%m-%d"))
    seller = ask("seller name", "anon")
    seller_addr = ask("seller address (odc_...)")
    buyer = ask("buyer name", "anon")
    buyer_addr = ask("buyer address (odc_...)")
    item = ask("what was exchanged (e.g. 'logo design')")
    odc = ask("amount in ODC")
    txid = ask("txid (or prefix) of the payment")

    if not all([seller_addr, buyer_addr, item, odc, txid]):
        print("error: missing required field"); sys.exit(1)
    try:
        amount = int(odc)
    except ValueError:
        print("error: odc must be an integer"); sys.exit(1)

    print(f"\nverifying tx {txid[:16]}...")
    tx = block = None
    for b in chain.chain:
        for t in b.transactions:
            if t.txid().startswith(txid):
                tx, block = t, b; break
        if tx: break
    if tx is None:
        print(f"error: tx {txid} not found in chain"); sys.exit(1)

    paid = sum(v for a, v in tx.outputs if a == seller_addr)
    if paid < amount:
        print(f"WARNING: tx pays {paid} ODC to {seller_addr}, not {amount}")
        if ask("continue anyway? (yes/no)", "no").lower() not in ("y", "yes"):
            sys.exit(1)
    else:
        confs = len(chain.chain) - block.index
        print(f"  OK — {paid} ODC to {seller_addr}")
        print(f"  block {block.index}  {block.hash[:16]}...  {confs} conf(s)")

    if TRADES_FILE.exists():
        content = TRADES_FILE.read_text()
    else:
        content = ("# Odicoin Trades\n\n"
                   "| Date | Seller | Buyer | Item | ODC | Txid |\n"
                   "|------|--------|-------|------|-----|------|\n")

    new_row = (f"| {date} | {seller} ({seller_addr[:12]}…) | "
               f"{buyer} ({buyer_addr[:12]}…) | {item} | {amount} | "
               f"{tx.txid()[:16]}… |")

    lines = content.splitlines()
    insert_at = len(lines)
    for i, line in enumerate(lines):
        if line.strip().startswith("|------"):
            insert_at = i + 1; break
    lines.insert(insert_at, new_row)
    TRADES_FILE.write_text("\n".join(lines) + "\n")
    print(f"\nadded to {TRADES_FILE.name}")

    if no_push:
        print("\n--no-push: skipping git.")
        print("\nTo contribute this trade to the repo:")
        print("  1. Fork https://github.com/agentfoxies/odicoin on GitHub")
        print("  2. Clone YOUR fork, copy TRADES.md into it (or edit there)")
        print("  3. Commit, push to your fork")
        print("  4. Open a Pull Request to the upstream repo")
        return

    code, out, err = git("add", "TRADES.md")
    if code != 0:
        print(f"git add failed: {err}"); sys.exit(1)

    msg = f"Trade: {item} for {amount} ODC ({buyer} -> {seller})"
    code, out, err = git("commit", "-m", msg)
    if code != 0:
        print(f"git commit failed: {err}"); sys.exit(1)
    print(out.splitlines()[0] if out else "committed")

    code, out, err = git("push")
    if code != 0:
        err_l = err.lower()
        if "permission" in err_l or "403" in err or "authentication" in err_l:
            print("\nYou don't have push access to this repo.")
            print("Options:")
            print("  • Run with --no-push and open a PR")
            print("  • Ask the maintainer to run: python3 verify.py trade")
        else:
            print(f"git push failed: {err}")
        sys.exit(1)
    print("pushed to origin/main")


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1].lower()

    if cmd == "sync":
        cmd_sync(); return

    if cmd == "trade":
        no_push = "--no-push" in sys.argv
        chain = load_chain()
        cmd_trade(chain, no_push=no_push)
        return

    if cmd not in ("tx", "addr", "block"):
        print(__doc__); return

    chain = load_chain()
    if cmd == "tx":
        if len(sys.argv) < 3: print("usage: verify.py tx <txid>"); return
        cmd_tx(chain, sys.argv[2])
    elif cmd == "addr":
        if len(sys.argv) < 3: print("usage: verify.py addr <address>"); return
        cmd_addr(chain, sys.argv[2])
    elif cmd == "block":
        if len(sys.argv) < 3: print("usage: verify.py block <hash>"); return
        cmd_block(chain, sys.argv[2])


if __name__ == "__main__":
    main()
