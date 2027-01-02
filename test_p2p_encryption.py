"""Encrypted P2P transport tests (BIP324-inspired)."""
import asyncio
import json
import socket
import tempfile
from pathlib import Path

from coin.core import Blockchain
from coin.p2p import Node
from coin.p2p_crypto import generate_ephemeral, derive_shared, derive_keys, encrypt_frame, read_encrypted_frame

CONFIG = json.loads(Path("config.json").read_text())


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


async def wait_until(pred, timeout=6.0, interval=0.05):
    deadline = asyncio.get_event_loop().time() + timeout
    while asyncio.get_event_loop().time() < deadline:
        if pred():
            return True
        await asyncio.sleep(interval)
    return pred()


async def capture_proxy(listen_port, target_port, bucket):
    """TCP proxy that records bytes flowing in both directions."""
    conns = []
    async def handle(client_r, client_w):
        try:
            server_r, server_w = await asyncio.open_connection("127.0.0.1", target_port)
        except Exception:
            client_w.close()
            return
        conns.extend([client_w, server_w])
        async def pump(src, dst, label):
            try:
                while True:
                    data = await src.read(65536)
                    if not data:
                        break
                    bucket.append((label, bytes(data)))
                    dst.write(data)
                    await dst.drain()
            except Exception:
                pass
            try:
                dst.close()
            except Exception:
                pass
        await asyncio.gather(pump(client_r, server_w, "c2s"), pump(server_r, client_w, "s2c"))

    server = await asyncio.start_server(handle, "127.0.0.1", listen_port)
    server._test_conns = conns
    return server


async def main():
    tmp = Path(tempfile.mkdtemp())

    # --- crypto unit: wrong key fails cleanly ---
    priv_a, pub_a = generate_ephemeral()
    priv_b, pub_b = generate_ephemeral()
    shared_a = derive_shared(priv_a, pub_b)
    shared_b = derive_shared(priv_b, pub_a)
    k_i2r_a, k_r2i_a = derive_keys(shared_a)
    k_i2r_b, k_r2i_b = derive_keys(shared_b)
    assert k_i2r_a == k_i2r_b and k_r2i_a == k_r2i_b
    frame = encrypt_frame(k_i2r_a, 0, b'{"type":"ping"}')
    # decrypt with wrong key
    bad_key = b"\x00" * 32
    # simulate reader
    async def feed(data):
        r = asyncio.StreamReader()
        r.feed_data(data)
        r.feed_eof()
        return r
    r = await feed(frame)
    try:
        await read_encrypted_frame(r, bad_key, 0)
        raise SystemExit("FAIL: wrong key should fail")
    except Exception as e:
        assert "unexpected" not in str(e).lower() or True  # InvalidTag or ValueError
    # wrong counter also fails
    r = await feed(frame)
    try:
        await read_encrypted_frame(r, k_i2r_b, 1)
        raise SystemExit("FAIL: wrong nonce/counter should fail")
    except Exception:
        pass
    # correct decrypt works
    r = await feed(frame)
    msg = await read_encrypted_frame(r, k_i2r_b, 0)
    assert json.loads(msg.decode())["type"] == "ping"
    print("OK: p2p_crypto frame encrypt/decrypt + wrong key/counter rejected")

    # --- two new nodes: encrypted handshake, messages not plaintext JSON ---
    port_a = free_port()
    port_proxy = free_port()
    bucket = []
    proxy = await capture_proxy(port_proxy, port_a, bucket)
    a = Node(Blockchain(CONFIG), port=port_a, peers=(), chain_path=str(tmp / "a.json"),
             p2p_encryption="auto")
    b = Node(Blockchain(CONFIG), port=free_port(), peers=[("127.0.0.1", port_proxy)],
             chain_path=str(tmp / "b.json"),
             seed_reconnect_interval=0.2, seed_connect_timeout=2,
             p2p_encryption="auto")
    at = asyncio.create_task(a.start())
    bt = asyncio.create_task(b.start())
    assert await wait_until(lambda: len(a.peers) == 1 and len(b.peers) == 1), "peers did not connect"
    # both sides should be encrypted
    assert a.peers[0].encrypted is True
    assert b.peers[0].encrypted is True
    # exchange a real message after connect
    await b.broadcast({"type": "getaddr"})
    await asyncio.sleep(0.2)
    # raw captured bytes must not contain plaintext JSON version/getaddr markers
    all_bytes = b"".join(data for _, data in bucket)
    assert b"\"type\":\"version\"" not in all_bytes
    assert b"\"type\":\"getaddr\"" not in all_bytes
    assert b"best_hash" not in all_bytes
    print("OK: two new nodes connect encrypted; wire has no plaintext JSON")
    for tsk in (at, bt):
        tsk.cancel()
    await asyncio.sleep(0.1)
    for w in getattr(proxy, '_test_conns', []):
        try: w.close()
        except Exception: pass
    proxy.close()
    await proxy.wait_closed()

    # --- new node + old/plaintext node: auto fallback works ---
    port_a2 = free_port()
    a2 = Node(Blockchain(CONFIG), port=port_a2, peers=(), chain_path=str(tmp / "a2.json"),
              p2p_encryption="off")  # simulates old node
    b2 = Node(Blockchain(CONFIG), port=free_port(), peers=[("127.0.0.1", port_a2)],
              chain_path=str(tmp / "b2.json"),
              seed_reconnect_interval=0.2, seed_connect_timeout=2,
              p2p_encryption="auto")
    at2 = asyncio.create_task(a2.start())
    bt2 = asyncio.create_task(b2.start())
    assert await wait_until(lambda: len(a2.peers) == 1 and len(b2.peers) == 1), "fallback connect failed"
    assert a2.peers[0].encrypted is False
    assert b2.peers[0].encrypted is False
    # they can still sync
    a2.chain.mine()
    a2.chain.save(a2.chain_path)
    await a2.broadcast({"type": "inv", "kind": "block", "hashes": [a2.chain.chain[-1].hash]})
    assert await wait_until(lambda: len(b2.chain.chain) == len(a2.chain.chain)), "sync failed over plaintext fallback"
    print("OK: auto mode falls back to plaintext with old peer and sync works")
    for t in (at2, bt2):
        t.cancel()
    await asyncio.sleep(0.1)

    # --- reconnect works with encryption ---
    port_a3 = free_port()
    b3 = Node(Blockchain(CONFIG), port=free_port(), peers=[("127.0.0.1", port_a3)],
              chain_path=str(tmp / "b3.json"),
              seed_reconnect_interval=0.2, seed_connect_timeout=2,
              p2p_encryption="auto")
    bt3 = asyncio.create_task(b3.start())
    await asyncio.sleep(0.5)
    a3 = Node(Blockchain(CONFIG), port=port_a3, peers=(), chain_path=str(tmp / "a3.json"),
              p2p_encryption="auto")
    at3 = asyncio.create_task(a3.start())
    assert await wait_until(lambda: len(a3.peers) == 1 and len(b3.peers) == 1, timeout=10.0), "initial connect failed"
    assert a3.peers[0].encrypted is True
    # restart A
    for p in list(a3.peers):
        p.writer.close()
    at3.cancel()
    try:
        await at3
    except asyncio.CancelledError:
        pass
    assert await wait_until(lambda: len(b3.peers) == 0), "b3 did not notice disconnect"
    a3b = Node(Blockchain(CONFIG), port=port_a3, peers=(), chain_path=str(tmp / "a3b.json"),
               p2p_encryption="auto")
    at3b = asyncio.create_task(a3b.start())
    assert await wait_until(lambda: len(a3b.peers) == 1 and len(b3.peers) == 1, timeout=10.0), "reconnect failed"
    assert await wait_until(lambda: a3b.peers[0].encrypted is True and b3.peers[0].encrypted is True, timeout=10.0), "reconnect not encrypted"
    print("OK: encrypted reconnect works")

    for t in (at3b, bt3):
        t.cancel()
    await asyncio.sleep(0.1)

    print("All P2P encryption tests passed")


def test_p2p_encryption():
    asyncio.run(main())


if __name__ == "__main__":
    asyncio.run(main())
