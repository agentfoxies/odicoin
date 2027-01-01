"""Payment protocol tests: URI roundtrip, invoice lifecycle, web dashboard API."""
import asyncio
import json
import socket
import tempfile
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from coin.core import Blockchain
from coin.crypto import KeyPair
from coin.p2p import Node
from coin.payments import InvoiceStore, build_uri, parse_uri, invoice_status
from coin.payment_server import ChainSnapshot, WebHTTPServer
from coin.rpc import rpc_call

CONFIG = json.loads(Path("config.json").read_text())


def free_ports(n):
    socks, ports = [], []
    for _ in range(n):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        socks.append(s)
        ports.append(s.getsockname()[1])
    for s in socks:
        s.close()
    return ports


class NodeThread:
    """Run a Node (P2P + RPC) on a background event loop for HTTP tests."""

    def __init__(self, chain, chain_path, p2p_port, rpc_port):
        self.node = Node(chain, port=p2p_port, peers=(),
                         chain_path=str(chain_path), rpc_port=rpc_port,
                         tx_rebroadcast_interval=3600)
        self.rpc_addr = ("127.0.0.1", rpc_port)
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.create_task(self.node.start())
        self.loop.run_forever()

    def start(self):
        self.thread.start()
        deadline = time.time() + 5
        while time.time() < deadline:
            try:
                return rpc_call(*self.rpc_addr, "getinfo", timeout=1)
            except (OSError, ValueError):
                time.sleep(0.05)
        raise RuntimeError("node RPC did not start")

    def stop(self):
        if getattr(self, "_stopped", False):
            return
        self._stopped = True

        async def _close():
            if self.node.rpc_server and self.node.rpc_server.server:
                self.node.rpc_server.server.close()
            for t in asyncio.all_tasks():
                if t is not asyncio.current_task():
                    t.cancel()
        try:
            asyncio.run_coroutine_threadsafe(_close(), self.loop).result(timeout=5)
        except Exception:
            pass
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)


def http_json(url, data=None):
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        url, data=body,
        headers={"Content-Type": "application/json"} if data is not None else {},
        method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            raw = r.read().decode()
            try:
                return r.status, json.loads(raw)
            except json.JSONDecodeError:
                return r.status, raw
    except urllib.error.HTTPError as e:
        raw = e.read().decode()
        try:
            return e.code, json.loads(raw)
        except json.JSONDecodeError:
            return e.code, raw


def test_uri():
    uri = build_uri("odc_abc", amount=50, label="Coffee", memo="order-1", expires_at=1700000000)
    p = parse_uri(uri)
    assert p == {"address": "odc_abc", "amount": 50, "label": "Coffee",
                 "memo": "order-1", "expires": 1700000000}, p
    print("OK: URI roundtrip")


def test_invoice_lifecycle():
    tmp = Path(tempfile.mkdtemp())
    chain = Blockchain(CONFIG); chain.mine()
    miner = chain.get_wallet(name="miner")
    store = InvoiceStore(tmp / "invoices.json")

    inv = store.create(amount=25, label="Test")
    assert invoice_status(chain, inv)["status"] == "pending"

    chain.create_transaction(miner.address, inv.address, 25, fee=1)
    chain.mine()
    s = invoice_status(chain, inv)
    assert s["status"] == "paid", s
    print(f"OK: invoice paid (txid {s['payment']['txid'][:16]}...)")


def test_snapshot_cache(tmp_path):
    tmp = tmp_path
    chain = Blockchain(CONFIG)
    chain.mine()
    path = tmp / "snap-chain.json"
    chain.save(path)

    snap = ChainSnapshot(path, initial_chain=chain)
    a = snap.get()
    assert a is chain
    assert snap.get() is a, "unchanged file should use the cached chain"

    time.sleep(0.02)
    height_before = len(chain.chain)
    chain.mine()
    chain.save(path)
    b = snap.get()
    assert b is not a and len(b.chain) == height_before + 1

    snap.invalidate()
    assert snap.get() is not b, "invalidate forces a reload"

    # adopt() marks an in-memory mutation as matching the current file
    chain2 = Blockchain(CONFIG)
    chain2.save(path)
    snap2 = ChainSnapshot(path, initial_chain=chain2)
    chain2.mine()
    snap2.adopt()
    assert snap2.get() is chain2
    print("OK: chain snapshot caches by file mtime and refreshes on change")


def test_web_dashboard(tmp_path):
    tmp = tmp_path
    chain = Blockchain(CONFIG)
    merchant = chain.create_wallet(name="merchant")
    chain.mine()
    chain.mine()
    chain_path = tmp / "web-chain.json"
    chain.save(chain_path)
    miner = chain.get_wallet(name="miner")
    miner_addr, merchant_addr = miner.address, merchant.address

    p2p_port, rpc_port = free_ports(2)
    # Separate chain object for the node, like the real separate processes.
    node_chain = Blockchain.load(chain_path)
    nt = NodeThread(node_chain, chain_path, p2p_port, rpc_port)
    info = nt.start()
    assert info["height"] == 3, info

    mer_pub = KeyPair.from_secret(merchant.secret).pubkey_hex()
    store = InvoiceStore(tmp / "web-invoices.json",
                         merchant_address=merchant_addr,
                         merchant_pubkey_hex=mer_pub,
                         hd_state_path=tmp / "web-hd_state.json")
    snapshot = ChainSnapshot(chain_path, initial_chain=chain)
    server = WebHTTPServer(("127.0.0.1", 0), snapshot, store,
                           rpc_addr=("127.0.0.1", rpc_port),
                           min_confirmations=1,
                           merchant_address=merchant_addr, initial_chain=chain)
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    try:
        status, html = http_json(base + "/")
        assert status == 200 and "Odicoin" in html and "Send ODC" in html
        assert "Receive ODC" in html and "Merchant - new invoice" in html
        status, pos_html = http_json(base + "/pos")
        assert status == 200 and pos_html == html
        print("OK: GET / and /pos serve the web dashboard")

        status, st = http_json(base + "/api/state")
        assert status == 200 and st["online"] is True and st["info"]["height"] == 3
        by_addr = {w["address"]: w for w in st["wallets"]}
        assert by_addr[miner_addr]["name"] == "miner"
        assert by_addr[miner_addr]["balance"] == 100
        assert by_addr[merchant_addr]["balance"] == 0
        print("OK: /api/state reports node info and wallet balances")

        # create a wallet from the website (RPC createwallet saves it)
        status, w = http_json(base + "/api/wallet", {"name": "alice"})
        assert status == 201 and w["name"] == "alice", w
        assert w["address"].startswith("odc_"), w
        alice_addr = w["address"]
        assert "secret" not in w, "web API must not expose the private key"
        status, st = http_json(base + "/api/state")
        by_addr = {x["address"]: x for x in st["wallets"]}
        assert by_addr[alice_addr]["name"] == "alice", by_addr
        assert by_addr[alice_addr]["balance"] == 0, by_addr
        saved_wallets_path = chain_path.with_name("wallets.json")
        if saved_wallets_path.exists():
            saved_wallets = json.loads(saved_wallets_path.read_text()).get("wallets", [])
        else:
            saved_wallets = json.loads(chain_path.read_text()).get("wallets", [])
        assert any(x["address"] == alice_addr and x["name"] == "alice"
                   for x in saved_wallets), "wallet not persisted by node"
        status, err = http_json(base + "/api/wallet", {"name": "alice"})
        assert status == 400 and "already exists" in err["error"], err
        status, auto = http_json(base + "/api/wallet", {})
        assert status == 201 and auto["name"] == "wallet1", auto
        assert auto["address"] != alice_addr
        status, err = http_json(base + "/api/wallet", {"name": "x" * 41})
        assert status == 400 and "too long" in err["error"], err
        print("OK: POST /api/wallet creates, persists and auto-names wallets")

        status, inv = http_json(base + "/invoices",
                                {"amount": 10, "label": "Test"})
        assert status == 201 and inv["amount"] == 10
        assert inv["index"] == 0 and inv["uri"].startswith("odc:")
        inv_id, inv_addr = inv["id"], inv["address"]
        status, ist = http_json(base + "/invoices/" + inv_id)
        assert status == 200 and ist["status"] == "pending"
        print(f"OK: POST /invoices -> {inv_id} ({inv_addr[:16]}...)")

        # send from miner to the invoice address via the web API
        status, sent = http_json(base + "/api/send", {
            "sender": miner_addr, "recipient": inv_addr,
            "amount": 10, "fee": 1})
        assert status == 200 and len(sent["txid"]) == 64, sent
        status, st = http_json(base + "/api/state")
        assert st["info"]["pending"] == 1, st["info"]
        assert {w["address"]: w["balance"] for w in st["wallets"]}[miner_addr] == 100
        print("OK: POST /api/send submits a pending transaction via node RPC")

        status, ist = http_json(base + "/invoices/" + inv_id)
        assert ist["status"] == "pending", ist

        status, block = http_json(base + "/api/mine", {})
        assert status == 200 and block["index"] == 3, block
        status, st = http_json(base + "/api/state")
        assert st["info"]["height"] == 4 and st["info"]["pending"] == 0
        bals = {w["address"]: w["balance"] for w in st["wallets"]}
        assert bals[miner_addr] == 140, bals   # 100 - 11 + 50 reward + 1 fee
        assert bals[merchant_addr] == 0, bals
        print("OK: POST /api/mine mines a block and balances update")

        status, ist = http_json(base + "/invoices/" + inv_id)
        assert status == 200 and ist["status"] == "paid", ist
        assert ist["payment"]["confirmations"] == 1
        assert ist["payment"]["block_index"] == 3
        print("OK: invoice becomes paid after send + mine")

        status, sw = http_json(base + "/api/sweep", {"fee": 1})
        assert status == 200 and len(sw["swept"]) == 1, sw
        assert sw["swept"][0]["amount"] == 9 and sw["mined"]["index"] == 4, sw
        status, st = http_json(base + "/api/state")
        bals = {w["address"]: w["balance"] for w in st["wallets"]}
        assert bals[merchant_addr] == 9, bals
        assert bals[miner_addr] == 191, bals   # 140 + 50 reward + 1 sweep fee
        print("OK: POST /api/sweep moves paid invoice funds to merchant")

        # second sweep has nothing left to move
        status, sw2 = http_json(base + "/api/sweep", {"fee": 1})
        assert status == 200 and sw2["swept"] == [], sw2

        # validation errors are reported as 400 JSON
        status, err = http_json(base + "/api/send", {
            "sender": miner_addr, "recipient": "not-an-address",
            "amount": 1, "fee": 1})
        assert status == 400 and "odc_" in err["error"], err
        status, err = http_json(base + "/invoices", {"amount": 0})
        assert status == 400, err
        status, err = http_json(base + "/invoices/doesnotexist")
        assert status == 404, err
        print("OK: web API rejects invalid input")

        # node offline -> state reports offline instead of crashing
        nt.stop()
        status, st = http_json(base + "/api/state")
        assert status == 200 and st["online"] is False and st["error"], st
        print("OK: /api/state reports node offline when RPC is down")
    finally:
        nt.stop()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    test_uri()
    test_invoice_lifecycle()
    tmp = Path(tempfile.mkdtemp())
    test_snapshot_cache(tmp)
    test_web_dashboard(Path(tempfile.mkdtemp()))
    print("\nAll payment tests passed")
