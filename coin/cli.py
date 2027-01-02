"""Command line interface for the tiny proof-of-work coin."""

import argparse
import getpass
import json
import os
import sys
from pathlib import Path

from .core import Blockchain

BASE_DIR = Path(__file__).resolve().parent.parent


def load_config():
    checkout_config = BASE_DIR / "config.json"
    packaged_config = Path(__file__).resolve().parent / "config.json"
    config_path = checkout_config if checkout_config.is_file() else packaged_config

    with config_path.open(encoding="utf-8") as f:
        return json.load(f)


def user_data_dir():
    """Return the per-user Odicoin data directory."""
    custom_dir = os.environ.get("ODC_DATA_DIR")
    if custom_dir:
        return Path(custom_dir).expanduser()

    xdg_dir = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg_dir).expanduser() if xdg_dir else Path.home() / ".local" / "share"
    return base / "odicoin"


def default_chain_path():
    # Preserve an existing source-checkout blockchain.
    checkout_chain = BASE_DIR / "blockchain.json"
    if checkout_chain.is_file():
        return checkout_chain

    return user_data_dir() / "blockchain.json"


def _wallet_password_from_args(args):
    pw_file = getattr(args, "wallet_password_file", None)
    if pw_file:
        return Path(pw_file).read_text(encoding="utf-8").rstrip("\n").rstrip("\r")
    return os.environ.get("ODC_WALLET_PASSWORD")


def _set_wallet_password(args):
    from .wallet_crypto import set_password
    pw = _wallet_password_from_args(args)
    if pw:
        set_password(pw)
        return pw
    return None


def _prompt_password(confirm=False):
    pw = getpass.getpass("Wallet password: ")
    if not pw:
        raise SystemExit("password cannot be empty")
    if confirm:
        pw2 = getpass.getpass("Confirm wallet password: ")
        if pw != pw2:
            raise SystemExit("passwords do not match")
    return pw


def open_chain(args):
    _set_wallet_password(args)
    config = load_config()
    path = Path(getattr(args, "file", None) or default_chain_path())
    if path.exists():
        chain = Blockchain.load(path)
    else:
        chain = Blockchain(config)
    return chain, path


def _load_wallet_file(path: Path):
    """Load wallets from wallets.json (preferred) or legacy blockchain.json."""
    wpath = path.with_name("wallets.json")
    if wpath.exists():
        wdata = json.loads(wpath.read_text())
        if isinstance(wdata, dict):
            return wpath, wdata, list(wdata.get("wallets", [])), "wallets"
        if isinstance(wdata, list):
            return wpath, {"version": 1, "wallets": wdata}, list(wdata), "wallets"
    data = json.loads(path.read_text())
    return path, data, list(data.get("wallets", [])), "blockchain"


def _save_wallet_file(target: Path, container: dict, wallets: list, source: str, blockchain_path: Path):
    container["wallets"] = wallets
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(target.suffix + ".tmp")
    tmp.write_text(json.dumps(container, indent=2))
    os.replace(str(tmp), str(target))
    try:
        os.chmod(target, 0o600)
    except Exception:
        pass
    # If we saved to wallets.json, strip wallets from blockchain.json.
    if source == "wallets":
        if blockchain_path.exists():
            b = json.loads(blockchain_path.read_text())
            if b.get("wallets"):
                b["wallets"] = []
                b["wallets_file"] = "wallets.json"
                btmp = blockchain_path.with_suffix(blockchain_path.suffix + ".tmp")
                btmp.write_text(json.dumps(b, indent=2))
                os.replace(str(btmp), str(blockchain_path))
    else:
        # Legacy file was blockchain.json; also migrate to wallets.json.
        wpath = blockchain_path.with_name("wallets.json")
        _save_wallet_file(wpath, {"version": 1, "wallets": wallets}, wallets, "wallets", blockchain_path)


def cmd_wallet(args):
    from .wallet_crypto import encrypt_secret, decrypt_secret, is_encrypted, set_password

    if args.action == "encrypt":
        path = Path(getattr(args, "file", None) or default_chain_path())
        if not path.exists():
            raise SystemExit("no chain file found: %s" % path)
        target, container, wallets, source = _load_wallet_file(path)
        if not wallets:
            raise SystemExit("no wallets to encrypt")
        if all(is_encrypted(w.get("secret", "")) for w in wallets):
            print("All wallets are already encrypted.")
            return
        pw = _wallet_password_from_args(args) or _prompt_password(confirm=True)
        changed = 0
        for w in wallets:
            sec = w.get("secret", "")
            if not is_encrypted(sec):
                w["secret"] = encrypt_secret(sec, pw)
                changed += 1
        _save_wallet_file(target, container, wallets, source, path)
        print("Encrypted %d wallet(s). Wallet file: %s" % (changed, path.with_name("wallets.json")))
        return

    if args.action == "decrypt":
        path = Path(getattr(args, "file", None) or default_chain_path())
        if not path.exists():
            raise SystemExit("no chain file found: %s" % path)
        target, container, wallets, source = _load_wallet_file(path)
        if not wallets:
            raise SystemExit("no wallets to decrypt")
        if not any(is_encrypted(w.get("secret", "")) for w in wallets):
            print("Wallets are not encrypted.")
            return
        pw = _wallet_password_from_args(args) or _prompt_password(confirm=False)
        changed = 0
        for w in wallets:
            sec = w.get("secret", "")
            if is_encrypted(sec):
                w["secret"] = decrypt_secret(sec, password=pw)
                changed += 1
        _save_wallet_file(target, container, wallets, source, path)
        print("Decrypted %d wallet(s). Wallet file: %s" % (changed, path.with_name("wallets.json")))
        return

    if args.action == "change-password":
        path = Path(getattr(args, "file", None) or default_chain_path())
        if not path.exists():
            raise SystemExit("no chain file found: %s" % path)
        target, container, wallets, source = _load_wallet_file(path)
        if not any(is_encrypted(w.get("secret", "")) for w in wallets):
            raise SystemExit("wallets are not encrypted; run `coin wallet encrypt` first")
        old_pw = _wallet_password_from_args(args) or _prompt_password(confirm=False)
        # new password prompt
        new_pw = getpass.getpass("New wallet password: ")
        if not new_pw:
            raise SystemExit("password cannot be empty")
        new_pw2 = getpass.getpass("Confirm new wallet password: ")
        if new_pw != new_pw2:
            raise SystemExit("passwords do not match")
        changed = 0
        for w in wallets:
            sec = w.get("secret", "")
            if is_encrypted(sec):
                plain = decrypt_secret(sec, password=old_pw)
                w["secret"] = encrypt_secret(plain, new_pw)
                changed += 1
        _save_wallet_file(target, container, wallets, source, path)
        print("Changed password for %d encrypted wallet(s). Wallet file: %s" % (changed, path.with_name("wallets.json")))
        return

    chain, path = open_chain(args)
    if args.action == "new":
        wallet = chain.create_wallet(name=args.name)
        print("Wallet created:")
        print("  name: %s" % (wallet.name or "-"))
        print("  address: %s" % wallet.address)
        print("  secret: %s" % wallet.secret)
        if wallet.is_encrypted:
            print("  (stored encrypted)")
        chain.save(path)
        return

    # list
    if not chain.wallets:
        print("No wallets.")
        return
    for wallet in chain.wallets.values():
        locked = " locked" if wallet.is_encrypted and wallet.keypair is None else ""
        print("%s  name=%s  balance=%d%s"
              % (wallet.address, wallet.name or "-", chain.get_balance(wallet.address), locked))


def cmd_send(args):
    chain, path = open_chain(args)
    try:
        amount = int(args.amount)
        fee = int(args.fee or 0)
    except ValueError:
        raise SystemExit("amount and fee must be integers")
    chain.create_transaction(args.sender, args.recipient, amount, fee=fee)
    print("Transaction created: %s -> %s amount=%d fee=%d"
          % (args.sender, args.recipient, amount, fee))
    chain.save(path)


def cmd_mine(args):
    if getattr(args, "rpc", None):
        from .rpc import rpc_call, parse_hostport
        host, port = parse_hostport(args.rpc)
        block = rpc_call(host, port, "mine")
        print("Mined block %d, hash=%s, nonce=%d (via rpc %s:%d)"
              % (block["index"], block["hash"], block["nonce"], host, port))
        return
    chain, path = open_chain(args)
    block = chain.mine()
    print("Mined block %d, hash=%s, nonce=%d" % (block.index, block.hash, block.nonce))
    chain.save(path)


def cmd_balance(args):
    if getattr(args, "rpc", None):
        from .rpc import rpc_call, parse_hostport
        host, port = parse_hostport(args.rpc)
        if args.address is None:
            raise SystemExit("balance --rpc requires an ADDRESS")
        print("address: %s" % args.address)
        print("balance: %d (via rpc %s:%d)"
              % (rpc_call(host, port, "getbalance", {"address": args.address}),
                 host, port))
        return
    chain, path = open_chain(args)
    if args.address is not None:
        try:
            wallet = chain.get_wallet(address=args.address)
        except ValueError as exc:
            print("error: %s" % exc)
            return
        print("address: %s" % wallet.address)
        print("balance: %d" % chain.get_balance(wallet.address))
    else:
        for wallet in chain.wallets.values():
            print("%s  balance=%d" % (wallet.address, chain.get_balance(wallet.address)))
    chain.save(path)


def cmd_info(args):
    config = load_config()
    chain, path = open_chain(args)
    print("name: %s" % chain.name)
    print("symbol: %s" % chain.symbol)
    print("difficulty: %d" % int(config.get("difficulty", 2)))
    print("block_reward: %d" % chain.block_reward)
    print("initial_supply: %d" % chain.initial_supply)
    print("wallets: %d" % len(chain.wallets))
    print("blocks: %d" % len(chain.chain))
    print("pending transactions: %d" % len(chain.pending))
    print("mempool ttl (seconds): %d" % chain.mempool_ttl)


def cmd_save(args):
    chain, path = open_chain(args)
    chain.save(path)
    print("Chain saved to %s" % path)


def cmd_load(args):
    path = Path(args.file or default_chain_path())
    if not path.exists():
        raise SystemExit("chain file not found: %s" % path)
    data = json.loads(path.read_text())
    chain = Blockchain.from_dict(data)
    print("Loaded chain with %d blocks from %s" % (len(chain.chain), path))


def _parse_peer_arg(value):
    """Parse a peer string: host:port or [host]:port, or comma/space-separated list."""
    peers = []
    for part in str(value).replace(",", " ").split():
        part = part.strip()
        if not part:
            continue
        if part.startswith("[") and "]:" in part:
            host, port = part.rsplit("]:", 1)
            host = host[1:]
        else:
            host, port = part.rsplit(":", 1)
        peers.append((host.strip(), int(port.strip())))
    return peers


def cmd_serve(args):
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    import asyncio
    from .p2p import Node
    chain, path = open_chain(args)
    peers = []
    for p in args.peer or []:
        peers.extend(_parse_peer_arg(p))
    # de-dupe while preserving order
    seen = set()
    deduped = []
    for hp in peers:
        if hp not in seen:
            seen.add(hp)
            deduped.append(hp)
    peers = deduped

    # Auto-default Tor proxy when any peer is a .onion address
    tor_proxy = None
    if getattr(args, "tor_proxy", None):
        tp = args.tor_proxy
        if ":" in tp:
            host, port = tp.rsplit(":", 1)
            tor_proxy = (host, int(port))
        else:
            tor_proxy = ("127.0.0.1", int(tp))
    elif any(h.endswith(".onion") for h, _ in peers):
        tor_proxy = ("127.0.0.1", 9050)
        print("Tor proxy auto-set to 127.0.0.1:9050 "
              "(override with --tor-proxy HOST:PORT)")
    if peers:
        print("Seed peers: " + ", ".join("%s:%s" % hp for hp in peers))

    if getattr(args, "tor", None):
        from .tor import read_onion_hostname
        onion = read_onion_hostname(args.tor)
        if onion:
            print(f"Onion address: {onion}:{args.port}")
        else:
            print(f"warning: no hostname in {args.tor} — is Tor running?")

    node = Node(chain, port=args.port, peers=peers, chain_path=str(path),
                rpc_port=args.rpc_port or None, tor_proxy=tor_proxy,
                p2p_encryption=getattr(args, "p2p_encryption", "auto"))
    try:
        asyncio.run(node.start())
    except KeyboardInterrupt:
        print("\nshutting down")
    finally:
        if node._dirty:
            node._persist()


def cmd_pos(args):
    from .payments import InvoiceStore
    from .payment_server import run_payment_server
    from .crypto import KeyPair
    from .rpc import rpc_call, parse_hostport
    chain, path = open_chain(args)

    if args.merchant_address:
        merchant_wallet = chain.get_wallet(address=args.merchant_address)
    else:
        merchant_name = args.merchant or "merchant"
        try:
            merchant_wallet = chain.get_wallet(name=merchant_name)
        except ValueError:
            raise SystemExit(
                "error: no wallet named %r in %s. Create one while the node "
                "is stopped: python3 -m coin wallet new --name %s"
                % (merchant_name, path, merchant_name))

    kp = merchant_wallet.require_keypair()
    merchant_pubkey_hex = kp.pubkey_hex()

    print("Merchant address: %s" % merchant_wallet.address)
    print("Merchant pubkey:  %s..." % merchant_pubkey_hex[:24])
    print("HD derivation enabled - each invoice gets a unique address")

    rpc_host, rpc_port = parse_hostport(
        getattr(args, "rpc", None) or "127.0.0.1:8433")
    try:
        info = rpc_call(rpc_host, rpc_port, "getinfo", timeout=3)
        print("Node RPC %s:%d: height %d, peers %d, pending %d"
              % (rpc_host, rpc_port, info["height"], info["peers"],
                 info["pending"]))
    except (OSError, ValueError) as e:
        print("warning: node RPC %s:%d is not reachable (%s). The web page "
              "will show offline until `coin serve` is running."
              % (rpc_host, rpc_port, e))

    store = InvoiceStore(
        path.parent / "invoices.json",
        merchant_address=merchant_wallet.address,
        merchant_pubkey_hex=merchant_pubkey_hex,
        hd_state_path=path.parent / "hd_state.json",
    )
    run_payment_server(chain, store, port=args.port,
                       min_confirmations=args.confirmations,
                       chain_file=str(path),
                       rpc_host=rpc_host, rpc_port=rpc_port,
                       merchant_address=merchant_wallet.address,
                       bind_host=getattr(args, "host", "127.0.0.1"))


def cmd_sweep(args):
    """Sweep paid invoice addresses back to the merchant's master wallet."""
    from .hd import derive_child_private
    from .payments import InvoiceStore, invoice_status
    from .crypto import KeyPair
    from .core import Wallet
    chain, path = open_chain(args)

    if args.merchant_address:
        merchant_wallet = chain.get_wallet(address=args.merchant_address)
    else:
        merchant_name = args.merchant or "merchant"
        merchant_wallet = chain.get_wallet(name=merchant_name)

    kp_master = merchant_wallet.require_keypair()
    merchant_pubkey_hex = kp_master.pubkey_hex()
    merchant_secret = merchant_wallet.secret_hex()

    store = InvoiceStore(
        path.parent / "invoices.json",
        merchant_address=merchant_wallet.address,
        merchant_pubkey_hex=merchant_pubkey_hex,
        hd_state_path=path.parent / "hd_state.json",
    )

    swept = 0
    for inv in store.all():
        if inv.index is None:
            continue  # legacy invoice, no HD secret to derive
        status = invoice_status(chain, inv, min_confirmations=1)
        if status["status"] != "paid":
            continue
        child_secret = derive_child_private(merchant_secret, inv.index)
        child_kp = KeyPair.from_secret(child_secret)
        if child_kp.address() != inv.address:
            print("WARNING: derivation mismatch for invoice %s" % inv.id)
            continue
        balance = chain.get_balance(inv.address)
        if balance <= args.fee:
            continue
        temp_wallet = Wallet(KeyPair.from_secret(child_secret), name="_sweep_" + inv.id[:8])
        chain.wallets[inv.address] = temp_wallet
        try:
            chain.create_transaction(inv.address, merchant_wallet.address,
                                     balance - args.fee, fee=args.fee)
            print("Swept %d ODC from invoice %s (index %d)"
                  % (balance - args.fee, inv.id, inv.index))
            swept += 1
        finally:
            chain.wallets.pop(inv.address, None)

    if swept > 0:
        print("Mining block to confirm %d sweep(s)..." % swept)
        chain.mine()
        chain.save(path)
        print("Done. Master balance: %d" % chain.get_balance(merchant_wallet.address))
    else:
        print("Nothing to sweep.")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="odicoin", description="Odicoin command-line interface"
    )
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("wallet", help="create/list/encrypt/decrypt/change-password wallets")
    p.add_argument("action", choices=["new", "list", "encrypt", "decrypt", "change-password"])
    p.add_argument("--name")
    p.add_argument("--wallet-password-file", help="file containing wallet password")
    p.add_argument("--file")

    p = sub.add_parser("send")
    p.add_argument("sender")
    p.add_argument("recipient")
    p.add_argument("amount")
    p.add_argument("--fee", type=int, default=0)
    p.add_argument("--wallet-password-file", help="file containing wallet password")
    p.add_argument("--file")

    p = sub.add_parser("mine")
    p.add_argument("--file")
    p.add_argument("--rpc", help="host:port of a running node's RPC, e.g. 127.0.0.1:8433")

    p = sub.add_parser("balance")
    p.add_argument("address", nargs="?", default=None)
    p.add_argument("--file")
    p.add_argument("--rpc", help="host:port of a running node's RPC, e.g. 127.0.0.1:8433")

    p = sub.add_parser("info")
    p.add_argument("--file")

    p = sub.add_parser("save")
    p.add_argument("--file")

    p = sub.add_parser("load")
    p.add_argument("--file")

    p = sub.add_parser("serve", help="run a P2P node")
    p.add_argument("--port", type=int, default=8333)
    p.add_argument("--peer", action="append",
                   help="seed peer host:port (repeatable; comma-separated list allowed)")
    p.add_argument("--rpc-port", type=int, default=8433,
                   help="RPC port for mine/balance (0 disables)")
    p.add_argument("--tor", help="hidden service directory (prints onion address)")
    p.add_argument("--tor-proxy", help="SOCKS5 proxy host:port for .onion peers (e.g. 127.0.0.1:9050)")
    p.add_argument("--p2p-encryption", choices=["on", "off", "auto"], default="auto",
                   help="P2P transport encryption: on, off, or auto (default: auto)")
    p.add_argument("--wallet-password-file", help="file containing wallet password (for encrypted wallets)")
    p.add_argument("--file")

    def add_web_args(p):
        p.add_argument("--host", default="127.0.0.1", help="bind host (default 127.0.0.1; use 0.0.0.0 only on trusted networks)")
        p.add_argument("--port", type=int, default=8080)
        p.add_argument("--confirmations", type=int, default=1)
        p.add_argument("--merchant", help="merchant wallet name (default: merchant)")
        p.add_argument("--merchant-address", help="explicit merchant address")
        p.add_argument("--rpc", default="127.0.0.1:8433",
                       help="node RPC host:port (default 127.0.0.1:8433)")
        p.add_argument("--wallet-password-file", help="file containing wallet password (for encrypted wallets)")
        p.add_argument("--file")

    p = sub.add_parser(
        "web", help="run the web dashboard (wallet, send, receive, merchant POS)")
    add_web_args(p)

    p = sub.add_parser("pos", help="alias for web: wallet dashboard + merchant POS")
    add_web_args(p)

    p = sub.add_parser("sweep", help="sweep paid invoice addresses to master wallet")
    p.add_argument("--merchant", help="merchant wallet name (default: merchant)")
    p.add_argument("--merchant-address", help="explicit merchant address")
    p.add_argument("--fee", type=int, default=1)
    p.add_argument("--wallet-password-file", help="file containing wallet password")
    p.add_argument("--file")

    p = sub.add_parser("gui", help="launch native desktop GUI (requires PyQt6)")
    p.add_argument("--rpc", default="127.0.0.1:8433", help="node RPC host:port")
    p.add_argument("--dashboard-url", default="http://127.0.0.1:8080")

    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return
    try:
        if args.command == "wallet":
            cmd_wallet(args)
        elif args.command == "send":
            cmd_send(args)
        elif args.command == "mine":
            cmd_mine(args)
        elif args.command == "balance":
            cmd_balance(args)
        elif args.command == "info":
            cmd_info(args)
        elif args.command == "save":
            cmd_save(args)
        elif args.command == "load":
            cmd_load(args)
        elif args.command == "serve":
            cmd_serve(args)
        elif args.command in ("pos", "web"):
            cmd_pos(args)
        elif args.command == "sweep":
            cmd_sweep(args)
        elif args.command == "gui":
            from .gui.app import run as run_gui
            raise SystemExit(run_gui(["--rpc", args.rpc, "--dashboard-url", args.dashboard_url]))
    except (ValueError, KeyError, FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        sys.exit(1)
