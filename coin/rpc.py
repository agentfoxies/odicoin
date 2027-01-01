"""Mining/control RPC for a running node.

One JSON request per TCP connection, newline-delimited, e.g.
    {"method": "mine", "params": {}}
Response:
    {"ok": true, "result": ...}   or   {"ok": false, "error": "..."}

Methods:
  getinfo      -> {height, best_hash, pending, peers, mempool_ttl_seconds}
  mine         -> mine one block on the node, broadcast it, persist, return block dict
  getbalance   -> params {"address": ...} -> balance (int)
  submitrawtx  -> params {"tx": {...}} -> txid; validated against the mempool,
                  added to pending, and gossiped to peers

This replaces the file watcher for the miner: `python3 -m coin mine
--rpc 127.0.0.1:8433` talks to the node process directly, so the node is
the single writer of its chain.
"""
import asyncio
import json
import logging
import socket

from .core import Transaction

log = logging.getLogger("rpc")

DEFAULT_RPC_PORT = 8433


class RPCServer:
    def __init__(self, node, host="127.0.0.1", port=DEFAULT_RPC_PORT):
        self.node = node
        self.host = host
        self.port = port
        self.lock = asyncio.Lock()
        self._mining = False
        self.server = None

    async def start(self):
        # submitrawtx carries a whole signed transaction; a payment that
        # gathers many small UTXOs can exceed asyncio's default 64 KiB line
        # limit, so allow the same 4 MiB limit as the P2P streams.
        self.server = await asyncio.start_server(
            self._handle, self.host, self.port, limit=4 * 1024 * 1024)
        log.info("rpc listening on %s:%d", self.host, self.port)
        return self.server

    async def _handle(self, reader, writer):
        try:
            try:
                line = await reader.readline()
            except ValueError:
                writer.write(b'{"ok": false, "error": "request too large"}\n')
                await writer.drain()
                return
            if not line:
                return
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                resp = {"ok": False, "error": "invalid JSON"}
            else:
                try:
                    resp = {"ok": True, "result": await self.dispatch(req)}
                except (ValueError, KeyError) as e:
                    resp = {"ok": False, "error": str(e)}
                except Exception as e:  # keep the server alive on any bug
                    log.exception("rpc error")
                    resp = {"ok": False, "error": "%s: %s" % (type(e).__name__, e)}
            writer.write((json.dumps(resp) + "\n").encode())
            await writer.drain()
        except (ConnectionResetError, BrokenPipeError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass

    async def dispatch(self, req):
        method = req.get("method")
        params = req.get("params") or {}
        chain = self.node.chain

        if method == "getinfo":
            return {
                "height": len(chain.chain),
                "best_hash": chain.chain[-1].hash if chain.chain else None,
                "pending": len(chain.pending),
                "peers": len(self.node.peers),
                "mempool_ttl_seconds": chain.mempool_ttl,
                "mining": self._mining,
            }

        if method == "getstate":
            # Single round-trip for dashboards: node info + wallet balances.
            info = {
                "height": len(chain.chain),
                "best_hash": chain.chain[-1].hash if chain.chain else None,
                "pending": len(chain.pending),
                "peers": len(self.node.peers),
                "mempool_ttl_seconds": chain.mempool_ttl,
                "mining": self._mining,
            }
            wallets = []
            for w in chain.wallets.values():
                wallets.append({
                    "name": w.name,
                    "address": w.address,
                    "balance": chain.get_balance(w.address),
                })
            return {"info": info, "wallets": wallets}

        if method == "mine":
            async with self.lock:
                if self._mining:
                    raise ValueError("A block is already being mined. Try again in a moment.")
                # Don't mine on a stale local chain.
                peer_heights = [int(getattr(p, "height", -1)) for p in self.node.peers if int(getattr(p, "height", -1)) >= 0]
                if peer_heights:
                    best_peer = max(peer_heights)
                    local_h = len(chain.chain) - 1
                    if local_h < best_peer - 5:
                        raise ValueError("Node is not synced yet (local %d / network %d). Wait for sync before mining." % (local_h, best_peer))
                self._mining = True
            try:
                async with self.lock:
                    # Snapshot a candidate under lock, then mine PoW without
                    # holding the mutation lock so other RPCs (getstate, send,
                    # createwallet) stay responsive under load.
                    block, selected = chain.prepare_mine()
                    target = chain.target
                await asyncio.to_thread(block.mine, target)
                async with self.lock:
                    try:
                        chain.commit_mined_block(block, selected)
                    except ValueError:
                        # Tip moved or selection became invalid; mine a fresh
                        # block synchronously under lock as a simple retry.
                        block = await asyncio.to_thread(chain.mine)
                    await self.node.broadcast(
                        {"type": "inv", "kind": "block", "hashes": [block.hash]})
                    self.node._persist()
                    return block.to_dict()
            finally:
                self._mining = False

        if method == "getbalance":
            return chain.get_balance(params["address"])

        if method == "listwallets":
            return [{"name": w.name, "address": w.address}
                    for w in chain.wallets.values()]

        if method == "createwallet":
            async with self.lock:
                name = str(params.get("name") or "").strip()
                if len(name) > 40:
                    raise ValueError("wallet name is too long (max 40 characters)")
                if name:
                    if any(w.name == name for w in chain.wallets.values()):
                        raise ValueError("a wallet named %r already exists" % name)
                else:
                    i = 1
                    while any(w.name == "wallet%d" % i
                              for w in chain.wallets.values()):
                        i += 1
                    name = "wallet%d" % i
                wallet = chain.create_wallet(name=name)
                # The node is the single writer of blockchain.json, so a
                # wallet created through RPC is saved by the node itself.
                self.node._persist()
                return {"name": wallet.name, "address": wallet.address}

        if method == "submitrawtx":
            tx = Transaction.from_dict(params["tx"])
            tid = tx.txid()
            async with self.lock:
                if tid in self.node.seen_tx:
                    return tid
                chain.validate_tx(tx, chain.unspent, chain.pending_spent,
                                  commit=False)
                self.node.seen_tx.add(tid)
                self.node.tx_cache[tid] = tx
                if tx not in chain.pending:
                    chain.pending.append(tx)
                    for inp in tx.inputs:
                        chain.pending_spent.add((inp["txid"], inp["vout"]))
                    chain._note_pending(tx)
                await self.node.broadcast(
                    {"type": "inv", "kind": "tx", "hashes": [tid]})
                self.node._persist()
                return tid

        if method == "send":
            sender = params.get("sender") or params.get("from")
            recipient = params.get("recipient") or params.get("to")
            amount = int(params.get("amount", 0))
            fee = int(params.get("fee", 0))
            if not sender or not recipient:
                raise ValueError("sender and recipient are required")
            if not str(recipient).startswith("odc_"):
                raise ValueError("recipient must be an odc_ address")
            if amount <= 0:
                raise ValueError("amount must be positive")
            if fee < 0:
                raise ValueError("fee must be non-negative")
            async with self.lock:
                tx = chain.create_transaction(sender, recipient, amount, fee=fee)
                tid = tx.txid()
                self.node.seen_tx.add(tid)
                self.node.tx_cache[tid] = tx
                await self.node.broadcast(
                    {"type": "inv", "kind": "tx", "hashes": [tid]})
                self.node._persist()
                return {"txid": tid, "sender": sender, "recipient": recipient,
                        "amount": amount, "fee": fee}

        if method == "getpeers":
            peers = []
            for p in self.node.peers:
                peers.append({
                    "host": p.host,
                    "port": p.port,
                    "height": p.height,
                    "best_hash": p.best_hash,
                    "encrypted": bool(getattr(p, "encrypted", False)),
                })
            return peers

        if method == "listunspent":
            address = params.get("address")
            if not address:
                raise ValueError("address is required")
            utxos = []
            for (txid, vout) in chain.address_index.get(address, ()):
                if (txid, vout) in chain.pending_spent:
                    continue
                outs = chain.unspent.get(txid)
                if not outs or vout >= len(outs) or outs[vout] is None:
                    continue
                utxos.append({"txid": txid, "vout": vout, "value": outs[vout]["value"], "address": address})
            utxos.sort(key=lambda x: (-x["value"], x["txid"], x["vout"]))
            return utxos

        if method == "listtransactions":
            # Simple wallet-aware tx listing for GUI. Scans recent chain blocks
            # and pending txs. Not a full index; capped for responsiveness.
            address = params.get("address")
            limit = int(params.get("limit", 200))
            limit = max(1, min(limit, 1000))
            offset = max(0, int(params.get("offset", 0)))
            addresses = set()
            if address:
                addresses.add(address)
            else:
                for w in chain.wallets.values():
                    addresses.add(w.address)
            height_tip = len(chain.chain)
            def _matches(tx, pending=False, height=None, timestamp=None):
                involved_out = any(a in addresses for (a, v) in tx.outputs)
                involved_in = False
                for inp in tx.inputs:
                    try:
                        from .crypto import address_from_pubkey
                        if address_from_pubkey(inp.get("pubkey", "")) in addresses:
                            involved_in = True
                            break
                    except Exception:
                        continue
                if not (involved_out or involved_in):
                    return None
                received = sum(v for (a, v) in tx.outputs if a in addresses)
                sent = sum(v for (a, v) in tx.outputs if a not in addresses) if involved_in else 0
                if involved_in and involved_out:
                    direction = "self"
                elif involved_in:
                    direction = "sent"
                else:
                    direction = "received"
                conf = 0 if pending or height is None else max(0, height_tip - height)
                return {
                    "txid": tx.txid(),
                    "height": height,
                    "timestamp": timestamp,
                    "pending": pending,
                    "confirmations": conf,
                    "direction": direction,
                    "received": received,
                    "sent": sent,
                    "fee": tx.fee,
                    "inputs": tx.inputs,
                    "outputs": [[a, v] for (a, v) in tx.outputs],
                }
            rows = []
            # pending first
            for tx in reversed(chain.pending):
                row = _matches(tx, pending=True)
                if row:
                    rows.append(row)
            # scan chain from tip backwards
            for b in reversed(chain.chain):
                for tx in b.transactions:
                    row = _matches(tx, pending=False, height=b.index, timestamp=b.timestamp)
                    if row:
                        rows.append(row)
                        if len(rows) >= limit:
                            return rows
            return rows[offset:offset + limit]

        raise ValueError("unknown method: %r" % (method,))


# ---------- synchronous client (used by the CLI) ----------

def parse_hostport(text, default_port=DEFAULT_RPC_PORT):
    host, sep, port = text.rpartition(":")
    if sep:
        return host or "127.0.0.1", int(port)
    return text, default_port


def rpc_call(host, port, method, params=None, timeout=120):
    """One request/response round-trip. Raises ValueError on RPC errors,
    OSError if the node is unreachable."""
    req = {"method": method, "params": params or {}}
    with socket.create_connection((host, port), timeout=timeout) as sock:
        sock.sendall((json.dumps(req) + "\n").encode())
        data = b""
        while not data.endswith(b"\n"):
            chunk = sock.recv(65536)
            if not chunk:
                break
            data += chunk
    if not data:
        raise ValueError("node RPC closed the connection with no response")
    resp = json.loads(data.decode())
    if not resp.get("ok"):
        raise ValueError(resp.get("error", "rpc error"))
    return resp.get("result")
