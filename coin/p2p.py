"""Asyncio P2P layer. Newline-delimited JSON over TCP.

Messages:
  version   {height, best_hash}
  inv       {kind: "block"|"tx", hashes: [...]}
  getdata   {kind, hash}
  block     {block: {...}}
  tx        {tx: {...}}
  getblocks {from_height}
  getheaders {locator, max}
  headers   {headers: [...]}
  getaddr   {}
  addr      {peers: [{host, port, ts}]}
"""
import asyncio
import json
import logging
import os
import time
from pathlib import Path

from .core import Blockchain, Block, Transaction

log = logging.getLogger("p2p")

MAX_ORPHANS = 100
BAD_BLOCK_PENALTY = 1
BAN_THRESHOLD = 10
MAX_ADDRS = 1000
MAX_ADDR_MSG = 200
MAX_PEERS = 16


class Peer:
    def __init__(self, node, reader, writer):
        self.node, self.reader, self.writer = node, reader, writer
        self.host = None          # set for outgoing connections to seed peers
        self.port = None
        self.height = -1
        self.best_hash = None
        self.score = 0
        self.banned = False
        self._sync_tip = None        # last header hash accepted from this peer
        self._sync_tip_index = None  # its block index
        self._sync_target = None     # last block body awaited in current batch
        # P2P encryption state (BIP324-inspired).
        self.encrypted = False
        self._enc_send_key = None
        self._enc_recv_key = None
        self._enc_send_nonce = 0
        self._enc_recv_nonce = 0

    def enable_encryption(self, send_key: bytes, recv_key: bytes):
        self.encrypted = True
        self._enc_send_key = send_key
        self._enc_recv_key = recv_key
        self._enc_send_nonce = 0
        self._enc_recv_nonce = 0

    async def send(self, msg):
        try:
            data = json.dumps(msg).encode()
            if self.encrypted:
                from .p2p_crypto import encrypt_frame
                frame = encrypt_frame(self._enc_send_key, self._enc_send_nonce, data)
                self._enc_send_nonce += 1
                self.writer.write(frame)
            else:
                self.writer.write(data + b"\n")
            await self.writer.drain()
        except (ConnectionResetError, BrokenPipeError, ValueError):
            pass

    async def handshake(self):
        await self.send({
            "type": "version",
            "height": len(self.node.chain.chain),
            "best_hash": self.node.chain.chain[-1].hash,
        })

    async def read_message(self):
        """Read one message (plaintext line or encrypted frame). Returns dict or None."""
        if self.encrypted:
            from .p2p_crypto import read_encrypted_frame
            data = await read_encrypted_frame(self.reader, self._enc_recv_key, self._enc_recv_nonce)
            self._enc_recv_nonce += 1
            return json.loads(data.decode())
        line = await self.reader.readline()
        if not line:
            return None
        return json.loads(line)

    async def read_loop(self, first_msg=None):
        try:
            if first_msg is not None:
                await self.node.handle(self, first_msg)
            while True:
                try:
                    msg = await self.read_message()
                except json.JSONDecodeError:
                    continue
                except ValueError as e:
                    # Bad encrypted frame / nonce / tag.
                    log.debug("dropping peer due to bad message: %s", e)
                    break
                if msg is None:
                    break
                await self.node.handle(self, msg)
                # Let other tasks (RPC, other peers, periodic flush) run even
                # while a large block batch is already buffered.
                await asyncio.sleep(0)
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError,
                asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            if self in self.node.peers:
                self.node.peers.remove(self)
            try:
                self.writer.close()
            except Exception:
                pass


def _normalize_peer_addr(host, port):
    host = str(host or "").strip().lower()
    if not host or len(host) > 255:
        return None
    if any(ch.isspace() for ch in host) or any(ch in host for ch in ":/\\#?@"):
        # allow IPv6 literals only in bracketless form? keep simple: reject
        # ambiguous forms; onion/hostname/ipv4 are fine.
        return None
    try:
        port = int(port)
    except (TypeError, ValueError):
        return None
    if port <= 0 or port > 65535:
        return None
    return (host, port)


class Node:
    def __init__(self, chain: Blockchain, port=8333, peers=(), chain_path=None,
                 rpc_port=None, mempool_prune_interval=60, tx_rebroadcast_interval=30,
                 tor_proxy=None, seed_reconnect_interval=15.0,
                 seed_connect_timeout=90.0, peers_path=None, p2p_encryption="auto"):
        self.chain = chain
        self.port = port
        self.seed_peers = []
        for host, port in peers:
            addr = _normalize_peer_addr(host, port)
            if addr:
                self.seed_peers.append(addr)
        self.seed_reconnect_interval = seed_reconnect_interval
        self.seed_connect_timeout = seed_connect_timeout
        self._seed_connecting = set()   # seed peers with a dial in progress
        self.peers = []
        self.orphans = {}          # prev_hash -> Block
        self.tx_cache = {}         # txid -> Transaction
        self.seen_tx = set()
        self.chain_path = chain_path
        self.peers_path = peers_path or (
            str(Path(chain_path).with_name("peers.json")) if chain_path else None)
        self.rpc_port = rpc_port
        self.rpc_server = None
        self.mempool_prune_interval = mempool_prune_interval
        self.tx_rebroadcast_interval = tx_rebroadcast_interval
        self.tor_proxy = tor_proxy
        mode = str(p2p_encryption or "auto").lower()
        if mode not in ("on", "off", "auto"):
            raise ValueError("p2p_encryption must be on, off, or auto")
        self.p2p_encryption = mode
        self._dirty = False          # chain changes not yet written to disk
        self._own_mtime = 0.0        # last mtime written by this node
        # Known peer addresses for PEX. Seeds are always included; discovered
        # peers are learned from addr messages and successful dials.
        self.known_peers = {}      # (host, port) -> {"ts": float, "seed": bool}
        now = time.time()
        for addr in self.seed_peers:
            self.known_peers[addr] = {"ts": now, "seed": True}
        self._load_known_peers()

    async def start(self):
        server = await asyncio.start_server(self._accept, "0.0.0.0", self.port, limit=4 * 1024 * 1024)
        log.info("listening on :%d", self.port)
        if self.rpc_port:
            from .rpc import RPCServer
            self.rpc_server = RPCServer(self, port=self.rpc_port)
            await self.rpc_server.start()
        if self.seed_peers:
            asyncio.create_task(self._maintain_seed_peers())
        asyncio.create_task(self._maintain_discovered_peers())
        if self.chain_path:
            asyncio.create_task(self._watch_file())
        asyncio.create_task(self._rebroadcast_txs())
        asyncio.create_task(self._expire_mempool())
        asyncio.create_task(self._persist_periodic())
        async with server:
            await server.serve_forever()

    async def _accept(self, reader, writer):
        if len(self.peers) >= MAX_PEERS:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:
                pass
            return
        peer = Peer(self, reader, writer)
        self.peers.append(peer)
        first_msg = None
        try:
            mode = self.p2p_encryption
            if mode == "off":
                await peer.handshake()
            else:
                # Read first line: either enc_hello (new peer) or plaintext version (old peer).
                line = await reader.readline()
                if not line:
                    raise ConnectionError("empty handshake")
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    msg = None
                if isinstance(msg, dict) and msg.get("type") == "enc_hello":
                    await self._complete_encryption_responder(peer, msg)
                    await peer.handshake()
                    log.info("p2p: encrypted connection from %s", writer.get_extra_info("peername"))
                elif mode == "on":
                    raise ValueError("peer did not offer required P2P encryption")
                else:
                    # auto fallback: old plaintext peer
                    await peer.handshake()
                    first_msg = msg
        except BaseException:
            if peer in self.peers:
                self.peers.remove(peer)
            try:
                writer.close()
            except Exception:
                pass
            return
        await peer.read_loop(first_msg=first_msg)

    async def _maintain_seed_peers(self):
        """Keep trying to reach each seed peer: dial it when we have no
        connection to it, and retry after failures. Without this, losing the
        connection (peer restart, Tor hiccup, laptop sleep) stranded a node
        with 0 peers until it was restarted by hand."""
        while True:
            for host, port in list(self.seed_peers):
                key = (host, port)
                if key in self._seed_connecting:
                    continue
                if any(p.host == host and p.port == port for p in self.peers):
                    continue
                asyncio.create_task(self._dial_seed(host, port))
            await asyncio.sleep(self.seed_reconnect_interval)

    async def _dial_seed(self, host, port):
        key = (host, port)
        self._seed_connecting.add(key)
        try:
            peer = await asyncio.wait_for(self.connect_to(host, port),
                                          timeout=self.seed_connect_timeout)
            if peer:
                log.info("connected to seed %s:%d", host, port)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.warning("connect %s:%d failed: %s (retrying every %gs)",
                        host, port, e, self.seed_reconnect_interval)
        finally:
            self._seed_connecting.discard(key)

    async def _maintain_discovered_peers(self):
        """Opportunistically connect to peers learned via PEX when we are
        below the peer cap. Seeds are handled separately and retried forever."""
        while True:
            await asyncio.sleep(max(5.0, self.seed_reconnect_interval))
            if len(self.peers) >= MAX_PEERS:
                continue
            candidates = []
            for (host, port), meta in self.known_peers.items():
                if meta.get("seed"):
                    continue
                if (host, port) in self._seed_connecting:
                    continue
                if any(p.host == host and p.port == port for p in self.peers):
                    continue
                candidates.append(((host, port), meta.get("ts", 0)))
            # Prefer recently seen addresses.
            candidates.sort(key=lambda x: x[1], reverse=True)
            for (host, port), _ in candidates[: max(0, MAX_PEERS - len(self.peers))]:
                if len(self.peers) >= MAX_PEERS:
                    break
                asyncio.create_task(self._dial_discovered(host, port))

    async def _dial_discovered(self, host, port):
        key = (host, port)
        if key in self._seed_connecting:
            return
        self._seed_connecting.add(key)
        try:
            peer = await asyncio.wait_for(self.connect_to(host, port),
                                          timeout=min(30.0, self.seed_connect_timeout))
            if peer:
                log.info("connected to discovered peer %s:%d", host, port)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.debug("connect discovered %s:%d failed: %s", host, port, e)
        finally:
            self._seed_connecting.discard(key)

    async def connect_to(self, host, port):
        if len(self.peers) >= MAX_PEERS:
            return None
        addr = _normalize_peer_addr(host, port)
        if addr is None:
            raise ValueError("invalid peer address %r:%r" % (host, port))
        host, port = addr
        if any(p.host == host and p.port == port for p in self.peers):
            return None
        if host.endswith(".onion") and self.tor_proxy:
            from .tor import socks5_connect
            reader, writer = await socks5_connect(
                self.tor_proxy[0], self.tor_proxy[1], host, port)
        else:
            reader, writer = await asyncio.open_connection(host, port, limit=4 * 1024 * 1024)
        peer = Peer(self, reader, writer)
        peer.host, peer.port = host, port
        self.peers.append(peer)
        first_msg = None
        try:
            mode = self.p2p_encryption
            if mode == "off":
                await peer.handshake()
            else:
                first_msg = await self._initiate_encryption_handshake(peer, mode)
                await peer.handshake()
        except BaseException:
            if peer in self.peers:
                self.peers.remove(peer)
            try:
                writer.close()
            except Exception:
                pass
            raise
        self._note_peer_addr(host, port)
        asyncio.create_task(peer.read_loop(first_msg=first_msg))
        return peer

    async def _initiate_encryption_handshake(self, peer, mode):
        """Initiator side: send enc_hello, negotiate. Returns first plaintext
        message to process if we fell back to plaintext (auto mode), else None."""
        from .p2p_crypto import generate_ephemeral, derive_shared, derive_keys
        priv, pub = generate_ephemeral()
        hello = {"type": "enc_hello", "pubkey": pub.hex()}
        peer.writer.write((json.dumps(hello) + "\n").encode())
        await peer.writer.drain()
        line = await peer.reader.readline()
        if not line:
            raise ConnectionError("peer closed during encryption handshake")
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            msg = None
        if isinstance(msg, dict) and msg.get("type") == "enc_hello_ack":
            peer_pub = bytes.fromhex(msg["pubkey"])
            shared = derive_shared(priv, peer_pub)
            k_i2r, k_r2i = derive_keys(shared)
            # initiator sends with k_i2r, receives with k_r2i
            peer.enable_encryption(send_key=k_i2r, recv_key=k_r2i)
            log.info("p2p: encrypted connection to %s:%s", peer.host, peer.port)
            return None
        if mode == "on":
            raise ValueError("peer did not support required P2P encryption")
        # auto fallback: peer spoke plaintext (likely old node). Process that msg.
        log.debug("p2p: plaintext fallback to %s:%s", peer.host, peer.port)
        return msg if isinstance(msg, dict) else None

    async def _complete_encryption_responder(self, peer, hello_msg):
        """Responder side: received enc_hello, send enc_hello_ack, enable encryption."""
        from .p2p_crypto import generate_ephemeral, derive_shared, derive_keys
        peer_pub = bytes.fromhex(hello_msg["pubkey"])
        priv, pub = generate_ephemeral()
        shared = derive_shared(priv, peer_pub)
        k_i2r, k_r2i = derive_keys(shared)
        ack = {"type": "enc_hello_ack", "pubkey": pub.hex()}
        peer.writer.write((json.dumps(ack) + "\n").encode())
        await peer.writer.drain()
        # responder sends with k_r2i, receives with k_i2r
        peer.enable_encryption(send_key=k_r2i, recv_key=k_i2r)

    async def broadcast(self, msg, exclude=None):
        for p in list(self.peers):
            if p is not exclude:
                await p.send(msg)

    # ---------- dispatch ----------

    async def handle(self, peer, msg):
        t = msg.get("type")
        if t == "version":
            await self._on_version(peer, msg)
        elif t == "inv":
            await self._on_inv(peer, msg)
        elif t == "getdata":
            await self._on_getdata(peer, msg)
        elif t == "block":
            await self._on_block(peer, msg)
        elif t == "tx":
            await self._on_tx(peer, msg)
        elif t == "getblocks":
            await self._on_getblocks(peer, msg)
        elif t == "getheaders":
            await self._on_getheaders(peer, msg)
        elif t == "headers":
            await self._on_headers(peer, msg)
        elif t == "getaddr":
            await self._on_getaddr(peer, msg)
        elif t == "addr":
            await self._on_addr(peer, msg)

    async def _send_getheaders(self, peer):
        """Ask peer for headers after our tip, or after the header stream we
        are already following from it (which may be a longer fork)."""
        locator = [b.hash for b in self.chain.chain[-10:]]
        tip = getattr(peer, "_sync_tip", None)
        if tip and tip not in locator:
            locator.append(tip)
        await peer.send({"type": "getheaders", "locator": locator, "max": 2000})

    async def _on_version(self, peer, msg):
        peer.height = msg.get("height", 0)
        peer.best_hash = msg.get("best_hash")
        peer._sync_tip = None
        peer._sync_tip_index = None
        peer._sync_target = None
        # Share known peer addresses (PEX) so the network can grow past the
        # initial seed list.
        try:
            await peer.send({"type": "getaddr"})
        except Exception:
            pass
        if peer.height > len(self.chain.chain):
            await self._send_getheaders(peer)

    async def _on_getblocks(self, peer, msg):
        start = max(0, int(msg.get("from_height", 0)))
        for b in self.chain.chain[start:]:
            await peer.send({"type": "block", "block": b.to_dict()})

    async def _on_getheaders(self, peer, msg):
        locator = set(msg.get("locator", []))
        max_headers = min(int(msg.get("max", 2000)), 2000)
        # find the highest block we have that the requester knows about
        start_idx = 0
        for i in range(len(self.chain.chain) - 1, -1, -1):
            if self.chain.chain[i].hash in locator:
                start_idx = i + 1
                break
        headers = [b.header_dict() for b in self.chain.chain[start_idx:start_idx + max_headers]]
        await peer.send({"type": "headers", "headers": headers})

    async def _on_headers(self, peer, msg):
        headers = msg.get("headers", [])
        if not headers:
            return
        # Continue this peer's header stream where we left off. For a fresh
        # stream the batch either extends our tip, forks off any block we
        # already know, or (when the peer matched none of our locator, e.g.
        # we are on a divergent fork) starts at the common genesis block.
        sync_tip = getattr(peer, "_sync_tip", None)
        start = 0
        if sync_tip is not None:
            prev_hash = sync_tip
            next_index = peer._sync_tip_index + 1
        elif self.chain.chain and headers[0].get("hash") == self.chain.chain[0].hash:
            prev_hash = self.chain.chain[0].hash
            next_index = 1
            start = 1
        else:
            prev_hash = headers[0].get("previous_hash")
            anchor = self.chain.blocks_by_hash.get(prev_hash)
            if anchor is None:
                return
            next_index = anchor.index + 1

        # verify each header: PoW + chain link + index
        need_blocks = []
        last_hash = None
        last_index = None
        for h in headers[start:]:
            if h.get("previous_hash") != prev_hash or h.get("index") != next_index:
                break
            if h.get("hash") not in self.chain.blocks_by_hash:
                # verify PoW: int(hash) < target
                try:
                    h_int = int(h["hash"], 16)
                except (KeyError, TypeError, ValueError):
                    break
                if h_int >= self.chain.target:
                    # allow legacy-static-difficulty headers
                    initial = self.chain._initial_target() if hasattr(self.chain, "_initial_target") else self.chain.target
                    if h_int >= initial:
                        break
                need_blocks.append(h)
            prev_hash = h["hash"]
            next_index += 1
            last_hash = h["hash"]
            last_index = h["index"]
        if last_hash is None:
            return
        peer._sync_tip = last_hash
        peer._sync_tip_index = last_index
        peer._sync_target = need_blocks[-1]["hash"] if need_blocks else None
        log.info("headers -> %d (requesting %d blocks)", last_index, len(need_blocks))
        # request bodies
        for h in need_blocks[:2000]:
            await peer.send({"type": "getdata", "kind": "block", "hash": h["hash"]})
        # if all headers were already known but peer is ahead, keep going
        if not need_blocks and peer.height > len(self.chain.chain):
            await self._send_getheaders(peer)

    async def _on_inv(self, peer, msg):
        kind = msg.get("kind", "block")
        for h in msg.get("hashes", []):
            if kind == "block":
                if h not in self.chain.blocks_by_hash:
                    await peer.send({"type": "getdata", "kind": "block", "hash": h})
            elif kind == "tx":
                if h not in self.seen_tx:
                    await peer.send({"type": "getdata", "kind": "tx", "hash": h})

    async def _on_getdata(self, peer, msg):
        kind, h = msg.get("kind", "block"), msg.get("hash")
        if kind == "block":
            b = self.chain.blocks_by_hash.get(h)
            if b:
                await peer.send({"type": "block", "block": b.to_dict()})
        elif kind == "tx":
            tx = self.tx_cache.get(h)
            if tx:
                await peer.send({"type": "tx", "tx": tx.to_dict()})

    # ---------- peer exchange (PEX) ----------

    def _load_known_peers(self):
        if not self.peers_path:
            return
        path = Path(self.peers_path)
        try:
            data = json.loads(path.read_text())
        except Exception:
            return
        for item in data if isinstance(data, list) else data.get("peers", []):
            if not isinstance(item, dict):
                continue
            addr = _normalize_peer_addr(item.get("host"), item.get("port"))
            if not addr:
                continue
            meta = self.known_peers.setdefault(addr, {"ts": 0.0, "seed": False})
            try:
                meta["ts"] = max(float(meta.get("ts", 0.0)), float(item.get("ts", 0.0)))
            except (TypeError, ValueError):
                pass
        self._prune_known_peers()

    def _save_known_peers(self):
        if not self.peers_path:
            return
        path = Path(self.peers_path)
        try:
            rows = [{"host": h, "port": p, "ts": m.get("ts", 0), "seed": bool(m.get("seed"))}
                    for (h, p), m in sorted(self.known_peers.items(),
                                            key=lambda x: x[1].get("ts", 0), reverse=True)]
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(rows[:MAX_ADDRS], indent=2))
        except OSError:
            pass

    def _prune_known_peers(self):
        if len(self.known_peers) <= MAX_ADDRS:
            return
        keep = sorted(self.known_peers.items(), key=lambda x: (x[1].get("seed"), x[1].get("ts", 0)), reverse=True)
        self.known_peers = dict(keep[:MAX_ADDRS])

    def _note_peer_addr(self, host, port, ts=None, seed=False):
        addr = _normalize_peer_addr(host, port)
        if not addr:
            return False
        host, port = addr
        # Never record our own obvious listening endpoint.
        if port == self.port and host in ("127.0.0.1", "localhost", "0.0.0.0"):
            return False
        meta = self.known_peers.setdefault(addr, {"ts": 0.0, "seed": False})
        meta["ts"] = max(float(meta.get("ts", 0.0)), float(ts or time.time()))
        meta["seed"] = bool(meta.get("seed") or seed)
        self._prune_known_peers()
        self._save_known_peers()
        return True

    async def _on_getaddr(self, peer, msg):
        rows = []
        for (host, port), meta in sorted(self.known_peers.items(),
                                         key=lambda x: x[1].get("ts", 0), reverse=True):
            if peer.host == host and peer.port == port:
                continue
            rows.append({"host": host, "port": port, "ts": int(meta.get("ts", 0))})
            if len(rows) >= MAX_ADDR_MSG:
                break
        await peer.send({"type": "addr", "peers": rows})

    async def _on_addr(self, peer, msg):
        rows = msg.get("peers") or []
        if not isinstance(rows, list):
            return
        added = 0
        for item in rows[:MAX_ADDR_MSG]:
            if not isinstance(item, dict):
                continue
            addr = _normalize_peer_addr(item.get("host"), item.get("port"))
            if not addr:
                continue
            host, port = addr
            if any(p.host == host and p.port == port for p in self.peers):
                self._note_peer_addr(host, port, ts=item.get("ts"))
                continue
            if self._note_peer_addr(host, port, ts=item.get("ts")):
                added += 1
                # Opportunistically connect when we are short on peers.
                if len(self.peers) < MAX_PEERS and (host, port) not in self._seed_connecting:
                    if (host, port) not in [(h, p) for h, p in self.seed_peers]:
                        asyncio.create_task(self._dial_discovered(host, port))
        if added:
            log.info("learned %d peer addresses via PEX (known=%d)", added, len(self.known_peers))

    def _penalize(self, peer, reason):
        peer.score += BAD_BLOCK_PENALTY
        log.debug("peer score %d/%d", peer.score, BAN_THRESHOLD)
        if peer.score >= BAN_THRESHOLD:
            log.warning("banning peer after %d invalid blocks", peer.score)
            try:
                peer.writer.close()
            except Exception:
                pass

    async def _on_block(self, peer, msg):
        try:
            block = Block.from_dict(msg["block"])
        except (KeyError, ValueError) as e:
            log.debug("bad block: %s", e)
            self._penalize(peer, "malformed block")
            return
        result = self.chain.add_block(block)
        log.info("block %s -> %s", block.hash[:12], result)
        if result == "invalid":
            self._penalize(peer, "invalid block")
            return
        if result == "orphan":
            self.orphans[block.previous_hash] = block
            if len(self.orphans) > MAX_ORPHANS:
                self.orphans.pop(next(iter(self.orphans)))   # evict oldest
            await peer.send({"type": "getdata", "kind": "block",
                             "hash": block.previous_hash})
            return
        if result in ("tip", "reorg"):
            catching_up = peer.height > len(self.chain.chain)
            if not catching_up:
                await self.broadcast(
                    {"type": "inv", "kind": "block", "hashes": [block.hash]},
                    exclude=peer,
                )
                await self._drain_orphans()
            self._dirty = True
            # Persist on every live block, but during catch-up let the
            # periodic flush save instead of rewriting the whole chain
            # file for each of thousands of blocks.
            if not catching_up or result == "reorg":
                self._persist()
            # continue header sync when we finished the current batch
            if catching_up:
                target = getattr(peer, "_sync_target", None)
                if target is not None and (block.hash == target or target in self.chain.blocks_by_hash):
                    peer._sync_target = None
                    await self._send_getheaders(peer)
                elif target is None and (block.index % 200 == 0):
                    # keep catch-up moving even if target tracking got lost
                    await self._send_getheaders(peer)
            return
        if result == "sidechain":
            # A fork block was stored. Once the batch target is in, pull the
            # next header batch so the longer fork can win.
            target = getattr(peer, "_sync_target", None)
            if target is not None and (block.hash == target or target in self.chain.blocks_by_hash):
                peer._sync_target = None
                await self._send_getheaders(peer)
            elif target is None and (block.index % 200 == 0):
                await self._send_getheaders(peer)

    async def _on_tx(self, peer, msg):
        try:
            tx = Transaction.from_dict(msg["tx"])
        except (KeyError, ValueError):
            self._penalize(peer, "malformed tx")
            return
        tid = tx.txid()
        if tid in self.seen_tx:
            return
        try:
            self.chain.validate_tx(tx, self.chain.unspent,
                                    self.chain.pending_spent, commit=False)
        except ValueError as e:
            log.debug("reject tx %s: %s", tid[:12], e)
            self._penalize(peer, "rejected tx")
            return
        if not self.chain.admit_to_mempool(tx):
            log.debug("mempool full; rejecting tx %s (fee rate too low)", tid[:12])
            return
        self.seen_tx.add(tid)
        self.tx_cache[tid] = tx
        await self.broadcast(
            {"type": "inv", "kind": "tx", "hashes": [tid]}, exclude=peer)
        self._persist()

    def _persist(self):
        if self.chain_path:
            self.chain.save(self.chain_path)
            try:
                self._own_mtime = os.stat(self.chain_path).st_mtime
            except OSError:
                pass
        self._dirty = False

    async def _persist_periodic(self):
        while True:
            await asyncio.sleep(5)
            if self._dirty:
                self._persist()

    async def _rebroadcast_txs(self):
        while True:
            await asyncio.sleep(self.tx_rebroadcast_interval)
            if self.chain.pending:
                tids = [tx.txid() for tx in self.chain.pending]
                log.debug("rebroadcasting %d pending txs", len(tids))
                await self.broadcast(
                    {"type": "inv", "kind": "tx", "hashes": tids})

    async def _expire_mempool(self):
        while True:
            await asyncio.sleep(self.mempool_prune_interval)
            dropped = self.chain.expire_pending()
            if dropped:
                for tid in dropped:
                    self.seen_tx.discard(tid)
                    self.tx_cache.pop(tid, None)
                log.info("expired %d mempool txs", len(dropped))
                self._persist()

    async def _drain_orphans(self):
        progress = True
        while progress:
            progress = False
            for ph, orphan in list(self.orphans.items()):
                if ph not in self.chain.blocks_by_hash:
                    continue
                del self.orphans[ph]
                result = self.chain.add_block(orphan)
                log.info("orphan %s -> %s", orphan.hash[:12], result)
                if result in ("tip", "reorg"):
                    await self.broadcast(
                        {"type": "inv", "kind": "block",
                         "hashes": [orphan.hash]})
                    progress = True

    # ---------- file watcher (CLI process) ↔ node ----------

    async def _watch_file(self):
        path = Path(self.chain_path)
        try:
            last_mtime = os.stat(path).st_mtime
        except OSError:
            last_mtime = 0.0
        last_len = len(self.chain.chain)
        while True:
            await asyncio.sleep(0.5)
            try:
                mtime = os.stat(path).st_mtime
            except FileNotFoundError:
                continue
            if mtime == last_mtime or mtime == self._own_mtime:
                continue
            last_mtime = mtime
            try:
                fresh = Blockchain.load(path)
            except (json.JSONDecodeError, OSError, ValueError):
                continue
            for b in fresh.chain[last_len:]:
                if self.chain.add_block(b) in ("tip", "reorg"):
                    await self.broadcast(
                        {"type": "inv", "kind": "block", "hashes": [b.hash]})
            last_len = len(fresh.chain)
            for tx in fresh.pending:
                tid = tx.txid()
                if tid in self.seen_tx:
                    continue
                try:
                    self.chain.validate_tx(tx, self.chain.unspent,
                                           self.chain.pending_spent,
                                           commit=False)
                except ValueError:
                    continue
                if not self.chain.admit_to_mempool(tx):
                    continue
                self.seen_tx.add(tid)
                self.tx_cache[tid] = tx
                await self.broadcast(
                    {"type": "inv", "kind": "tx", "hashes": [tid]})
