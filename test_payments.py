"""Payment protocol tests: URI roundtrip, invoice lifecycle, HTTP server."""
import json, tempfile, threading, time, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from coin.core import Blockchain
from coin.payments import InvoiceStore, build_uri, parse_uri, invoice_status
from coin.payment_server import PaymentHTTPHandler

CONFIG = json.loads(Path("config.json").read_text())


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
    assert s["payment"]["amount"] >= 25
    print(f"OK: invoice paid (txid {s['payment']['txid'][:16]}...)")
    return chain, store, inv


def test_http_server(chain, store):
    server = ThreadingHTTPServer(("127.0.0.1", 0), PaymentHTTPHandler)
    server.chain = chain
    server.store = store
    server.chain_file = None
    server.min_confirmations = 1
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()

    with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
        assert "Odicoin POS" in r.read().decode()
    print("OK: GET / serves POS page")

    req = urllib.request.Request(f"http://127.0.0.1:{port}/invoices",
        data=json.dumps({"amount": 10}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        created = json.loads(r.read())
    assert created["amount"] == 10 and created["uri"].startswith("odc:")
    print(f"OK: POST /invoices -> {created['id']}")

    new_inv = store.get(created["id"])
    chain.create_transaction(chain.get_wallet(name="miner").address,
                             new_inv.address, 10, fee=1)
    chain.mine()
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/invoices/{created['id']}") as r:
        status = json.loads(r.read())
    assert status["status"] == "paid", status
    print("OK: invoice becomes paid after tx+mine")
    server.shutdown()


def test_http_chain_cache(tmp):
    """The POS must not replay the whole chain on every request; it caches
    by chain_file mtime and refreshes when a new block is saved."""
    chain = Blockchain(CONFIG); chain.mine()
    path = tmp / "cache-chain.json"
    chain.save(path)
    store = InvoiceStore(tmp / "cache-invoices.json")
    server = ThreadingHTTPServer(("127.0.0.1", 0), PaymentHTTPHandler)
    server.chain = chain
    server.store = store
    server.chain_file = str(path)
    server.min_confirmations = 1
    server.chain_cache = None
    server.chain_cache_key = None
    server.chain_lock = threading.Lock()
    port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"

    # The static POS page must not trigger a chain load.
    with urllib.request.urlopen(base + "/") as r:
        assert "Odicoin POS" in r.read().decode()
    assert server.chain_cache_key is None

    req = urllib.request.Request(base + "/invoices",
        data=json.dumps({"amount": 7}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req) as r:
        created = json.loads(r.read())
    inv = store.get(created["id"])

    # First status check loads and caches the file chain.
    with urllib.request.urlopen(base + "/invoices/" + created["id"]) as r:
        assert json.loads(r.read())["status"] == "pending"
    first_key = server.chain_cache_key
    assert first_key is not None
    cached_obj = server.chain_cache
    with urllib.request.urlopen(base + "/invoices/" + created["id"]) as r:
        assert json.loads(r.read())["status"] == "pending"
    assert server.chain_cache is cached_obj, "unchanged file should use cache"

    # A new block on disk invalidates the cache and marks the invoice paid.
    time.sleep(0.02)
    chain.create_transaction(chain.get_wallet(name="miner").address,
                             inv.address, 7, fee=1)
    chain.mine()
    chain.save(path)
    with urllib.request.urlopen(base + "/invoices/" + created["id"]) as r:
        assert json.loads(r.read())["status"] == "paid"
    assert server.chain_cache_key != first_key
    assert server.chain_cache is not cached_obj
    server.shutdown()
    server.server_close()
    print("OK: POS caches chain by file mtime and refreshes on new blocks")


if __name__ == "__main__":
    test_uri()
    chain, store, inv = test_invoice_lifecycle()
    test_http_server(chain, store)
    test_http_chain_cache(Path(tempfile.mkdtemp()))
    print("\nAll payment tests passed")
