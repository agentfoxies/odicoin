"""Asyncio P2P layer. Newline-delimited JSON over TCP.

Messages:
  version   {height, best_hash}
  inv       {kind: "block"|"tx", hashes: [...]}
  getdata   {kind, hash}
  block     {block: {...}}
  tx        {tx: {...}}
  getblocks {from_height}
"""
import asyncio
import json
import logging
import os
from pathlib import Path

from .core import Blockchain, Block, Transaction

log = logging.getLogger("p2p")

MAX_ORPHANS = 100
BAD_BLOCK_PENALTY = 1
BAN_THRESHOLD = 10


class Peer:
    def __init__(self, node, reader, writer):
        self.node, self.reader, self.writer = node, reader, writer
        self.height = -1
        self.best_hash = None
        self.score = 0
        self.banned = False

    async def send(self, msg):
        try:
            self.writer.write((json.dumps(msg) + "\n").encode())
            await self.writer.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass

    async def handshake(self):
        await self.send({
            "type": "version",
            "height": len(self.node.chain.chain),
            "best_hash": self.node.chain.chain[-1].hash,
        })

    async def read_loop(self):
        try:
            while True:
                line = await self.reader.readline()
                if not line:
                    break
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                await self.node.handle(self, msg)
        except (ConnectionResetError, BrokenPipeError, asyncio.CancelledError):
            pass
        finally:
            if self in self.node.peers:
                self.node.peers.remove(self)
            try:
                self.writer.close()
            except Exception:
                pass


class Node:
    def __init__(self, chain: Blockchain, port=8333, peers=(), chain_path=None,
                 rpc_port=None, mempool_prune_interval=60, tx_rebroadcast_interval=30,
                 tor_proxy=None):
        self.chain = chain
        self.port = port
        self.seed_peers = list(peers)
        self.peers = []
        self.orphans = {}          # prev_hash -> Block
        self.tx_cache = {}         # txid -> Transaction
        self.seen_tx = set()
        self.chain_path = chain_path
        self.rpc_port = rpc_port
        self.rpc_server = None
        self.mempool_prune_interval = mempool_prune_interval
        self.tx_rebroadcast_interval = tx_rebroadcast_interval
        self.tor_proxy = tor_proxy

    async def start(self):
        server = await asyncio.start_server(self._accept, "0.0.0.0", self.port, limit=4 * 1024 * 1024)
        log.info("listening on :%d", self.port)
        if self.rpc_port:
            from .rpc import RPCServer
            self.rpc_server = RPCServer(self, port=self.rpc_port)
            await self.rpc_server.start()
        for host, port in self.seed_peers:
            try:
                await self.connect_to(host, port)
            except OSError as e:
                log.warning("connect %s:%d failed: %s", host, port, e)
        if self.chain_path:
            asyncio.create_task(self._watch_file())
        asyncio.create_task(self._rebroadcast_txs())
        asyncio.create_task(self._expire_mempool())
        async with server:
            await server.serve_forever()

    async def _accept(self, reader, writer):
        peer = Peer(self, reader, writer)
        self.peers.append(peer)
        await peer.handshake()
        await peer.read_loop()

    async def connect_to(self, host, port):
        if host.endswith(".onion") and self.tor_proxy:
            from .tor import socks5_connect
            reader, writer = await socks5_connect(
                self.tor_proxy[0], self.tor_proxy[1], host, port)
        else:
            reader, writer = await asyncio.open_connection(host, port, limit=4 * 1024 * 1024)
        peer = Peer(self, reader, writer)
        self.peers.append(peer)
        await peer.handshake()
        asyncio.create_task(peer.read_loop())
        return peer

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

    async def _on_version(self, peer, msg):
        peer.height = msg.get("height", 0)
        peer.best_hash = msg.get("best_hash")
        if peer.height > len(self.chain.chain):
            locator = [b.hash for b in self.chain.chain[-10:]]  # last 10 hashes
            await peer.send({"type": "getheaders",
                             "locator": locator, "max": 2000})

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
        # verify each header: PoW + chain link
        prev_hash = self.chain.chain[-1].hash if self.chain.chain else None
        need_blocks = []
        for h in headers:
            if not prev_hash or h.get("previous_hash") != prev_hash:
                # allow connecting to our tip if the first header extends it
                if prev_hash and h.get("previous_hash") != prev_hash:
                    break
            if h.get("hash") in self.chain.blocks_by_hash:
                prev_hash = h["hash"]
                continue
            # verify PoW: int(hash) < target
            try:
                h_int = int(h["hash"], 16)
                if h_int >= self.chain.target:
                    # allow legacy-static-difficulty headers
                    initial = self.chain._initial_target() if hasattr(self.chain, "_initial_target") else self.chain.target
                    if h_int >= initial:
                        break
            except Exception:
                break
            need_blocks.append(h)
            prev_hash = h["hash"]
        peer._sync_target = need_blocks[-1]["hash"] if need_blocks else None
        # request bodies
        for h in need_blocks[:2000]:
            await peer.send({"type": "getdata", "kind": "block", "hash": h["hash"]})
        # if all headers were already known but peer is ahead, keep going
        if not need_blocks and peer.height > len(self.chain.chain):
            locator = [b.hash for b in self.chain.chain[-10:]]
            await peer.send({"type": "getheaders", "locator": locator, "max": 2000})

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
        log.info("block %s → %s", block.hash[:12], result)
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
            await self.broadcast(
                {"type": "inv", "kind": "block", "hashes": [block.hash]},
                exclude=peer,
            )
            await self._drain_orphans()
            self._persist()
            # continue header sync when we finished the current batch
            if peer.height > len(self.chain.chain):
                target = getattr(peer, "_sync_target", None)
                if target is None or block.hash == target or target in self.chain.blocks_by_hash:
                    peer._sync_target = None
                    locator = [b.hash for b in self.chain.chain[-10:]]
                    await peer.send({"type": "getheaders",
                                     "locator": locator, "max": 2000})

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
                log.info("orphan %s → %s", orphan.hash[:12], result)
                if result in ("tip", "reorg"):
                    await self.broadcast(
                        {"type": "inv", "kind": "block",
                         "hashes": [orphan.hash]})
                    progress = True

    # ---------- file watcher (CLI process) ↔ node ----------

    async def _watch_file(self):
        path = Path(self.chain_path)
        last_mtime, last_len = 0.0, len(self.chain.chain)
        while True:
            await asyncio.sleep(0.5)
            try:
                mtime = os.stat(path).st_mtime
            except FileNotFoundError:
                continue
            if mtime == last_mtime:
                continue
            last_mtime = mtime
            try:
                fresh = Blockchain.from_dict(json.loads(path.read_text()))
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
