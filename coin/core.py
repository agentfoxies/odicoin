"""A tiny proof-of-work cryptocurrency engine (Bitcoin-style).

Pure Python 3 standard library (plus the `ecdsa` package for keys/signatures).

Design goals (Bitcoin-like):
- target-based proof of work: a block hash is valid if int(hash, 16) < target
- UTXO accounting: balances are computed from unspent transaction outputs
- transactions: inputs are previous outputs (txid, vout) and are signed
  with the pubkey of the address that owns them
- transaction fees: the difference between inputs and outputs goes to the
  miners (via the block's coinbase)
- every block ends with a coinbase paying the block reward plus collected
  fees to the miner
- full chain validation on load (signatures, PoW, utxo coverage)
"""

import hashlib
import json
import os
import time
from pathlib import Path

from .crypto import KeyPair, address_from_pubkey, verify, hash256

ZERO_HASH = "0" * 64


def sha256_hex(data: str) -> str:
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def sha256d(b: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(b).digest()).digest()


def merkle_root(txids):
    """Bitcoin-style merkle root: pairwise SHA256d, odd layer duplicates last."""
    if not txids:
        return "0" * 64
    layer = [bytes.fromhex(t) for t in txids]
    while len(layer) > 1:
        if len(layer) % 2:
            layer.append(layer[-1])
        layer = [sha256d(a + b) for a, b in zip(layer[0::2], layer[1::2])]
    return layer[0].hex()


class Transaction:
    """A Bitcoin-style transaction.

    inputs: list of dicts: {"txid": str, "vout": int, "pubkey": str, "sig": str}
    outputs: list of (address, value)
    fee: total inputs minus total outputs
    """

    def __init__(self, inputs, outputs, fee=0):
        self.inputs = list(inputs)
        self.outputs = list(outputs)
        self.fee = fee

    def sighash(self) -> bytes:
        stripped = {
            "type": "tx",
            "inputs": [{"txid": i["txid"], "vout": i["vout"]} for i in self.inputs],
            "outputs": [[a, v] for (a, v) in self.outputs],
            "fee": self.fee,
        }
        return hash256(json.dumps(stripped, sort_keys=True).encode())

    def txid(self) -> str:
        payload = json.dumps(self.to_dict(), sort_keys=True)
        return hash256(payload.encode()).hex()

    def byte_size(self) -> int:
        """Approximate serialized size in bytes (Bitcoin-ish: 148/in, 34/out)."""
        return 10 + 148 * len(self.inputs) + 34 * len(self.outputs)

    def fee_rate(self) -> float:
        return self.fee / max(1, self.byte_size())

    def to_dict(self):
        return {
            "type": "tx",
            "inputs": self.inputs,
            "outputs": [[a, v] for (a, v) in self.outputs],
            "fee": self.fee,
        }

    @classmethod
    def from_dict(cls, data):
        if data.get("type", "tx") != "tx":
            raise ValueError("unsupported transaction type: %r" % (data.get("type"),))
        return cls(data["inputs"], data["outputs"], int(data["fee"]))


class Wallet:
    """A wallet: an ECDSA keypair; address is derived from the pubkey.

    `secret` is the stored secret value (plaintext hex or `enc:...` encrypted).
    When a wallet is encrypted and no password is available, `keypair` is None
    and the wallet can be used for balance/lookups but not for signing.
    """

    def __init__(self, keypair, name=None, secret=None, address=None):
        self.keypair = keypair
        if keypair is not None:
            self.address = keypair.address()
            self.secret = keypair.secret_hex() if secret is None else secret
        else:
            # Locked encrypted wallet: address/secret come from stored data.
            if not address or not secret:
                raise ValueError("locked wallet requires address and stored secret")
            self.address = address
            self.secret = secret
        self.name = name

    @classmethod
    def create(cls, name=None):
        return cls(KeyPair.generate(), name=name)

    @property
    def is_encrypted(self):
        from .wallet_crypto import is_encrypted
        return is_encrypted(self.secret)

    def secret_hex(self, password=None):
        """Return decrypted plaintext secret hex. Raises a clear error if the
        wallet is encrypted and no password is available."""
        from .wallet_crypto import decrypt_secret
        return decrypt_secret(self.secret, password=password)

    def require_keypair(self):
        if self.keypair is None:
            from .wallet_crypto import is_encrypted
            if is_encrypted(self.secret):
                raise ValueError(
                    "wallet is encrypted — pass --wallet-password-file or run `coin wallet decrypt`")
            raise ValueError("wallet keypair is unavailable")
        return self.keypair

    def to_dict(self):
        data = {"address": self.address, "secret": self.secret}
        if self.name:
            data["name"] = self.name
        return data

    @classmethod
    def from_dict(cls, data):
        from .wallet_crypto import is_encrypted, decrypt_secret, get_password
        secret = data["secret"]
        name = data.get("name")
        if is_encrypted(secret):
            password = get_password()
            if password:
                plain = decrypt_secret(secret, password=password)
                kp = KeyPair.from_secret(plain)
                # Preserve the stored encrypted secret (do not leak plaintext).
                w = cls(kp, name=name, secret=secret)
                # Sanity check: address must match stored address if present.
                stored_addr = data.get("address")
                if stored_addr and stored_addr != w.address:
                    raise ValueError("encrypted wallet address does not match secret")
                return w
            # No password: load as locked wallet (balance/lookups still work).
            addr = data.get("address")
            if not addr:
                raise ValueError("encrypted wallet missing address field")
            return cls(None, name=name, secret=secret, address=addr)
        # Plaintext legacy wallet.
        kp = KeyPair.from_secret(secret)
        w = cls(kp, name=name, secret=secret)
        stored_addr = data.get("address")
        if stored_addr and stored_addr != w.address:
            # Keep old behavior tolerant? No, better be strict.
            raise ValueError("wallet address does not match secret")
        return w


class Block:
    def __init__(self, index, timestamp, transactions, previous_hash,
                 nonce=None, hash_value=None, merkle_root_value=None):
        self.index = index
        self.timestamp = timestamp
        self.transactions = transactions
        self.previous_hash = previous_hash
        self.nonce = nonce
        self.hash = hash_value
        self.merkle_root = merkle_root_value or merkle_root(
            [tx.txid() for tx in transactions]
        )

    def compute_hash(self):
        payload = {
            "index": self.index,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "merkle_root": self.merkle_root,
            "nonce": self.nonce,
        }
        return sha256_hex(json.dumps(payload, sort_keys=True))

    def mine(self, target):
        """Find a nonce so that int(hash, 16) < target (Bitcoin-style PoW)."""
        nonce = 0
        while True:
            self.nonce = nonce
            self.hash = self.compute_hash()
            if int(self.hash, 16) < target:
                return self.hash
            nonce += 1

    def header_dict(self):
        return {
            "index": self.index,
            "timestamp": self.timestamp,
            "previous_hash": self.previous_hash,
            "merkle_root": self.merkle_root,
            "nonce": self.nonce,
            "hash": self.hash,
        }

    def to_dict(self):
        return {
            **self.header_dict(),
            "transactions": [tx.to_dict() for tx in self.transactions],
        }

    @classmethod
    def from_dict(cls, data):
        txs = [Transaction.from_dict(t) for t in data["transactions"]]
        b = cls(
            index=data["index"],
            timestamp=data["timestamp"],
            transactions=txs,
            previous_hash=data["previous_hash"],
            nonce=data["nonce"],
            hash_value=data["hash"],
            merkle_root_value=data.get("merkle_root"),
        )
        # verify merkle_root matches the body
        computed = merkle_root([tx.txid() for tx in txs])
        if computed != b.merkle_root:
            raise ValueError("merkle_root mismatch in block %d" % data["index"])
        return b


class Blockchain:
    """The chain: wallets, UTXOs, pending transactions and mined blocks."""

    def __init__(self, config):
        self.config = config
        self.name = config.get("name", "Odicoin")
        self.symbol = config.get("symbol", "ODC")
        if "target" in config:
            self.target = int(config["target"], 16)
        else:
            difficulty = int(config.get("difficulty", 2))
            self.target = int("0" * difficulty + "f" * (64 - difficulty), 16)
        self.block_reward = int(config.get("block_reward", 50))
        self.initial_supply = int(config.get("initial_supply", 1000000))
        self.miner = config.get("miner", "miner")
        self.block_time = int(config.get("block_time", 30))
        self.adjust_interval = int(config.get("adjust_interval", 60))
        self.mempool_ttl = int(config.get("mempool_ttl_seconds", 86400))
        self.wallets = {}    # address -> Wallet
        self.chain = []
        self.pending = []
        self.pending_spent = set()   # (txid, vout) claimed by pending txs
        self.pending_added_at = {}   # txid -> unix timestamp first seen
        self.unspent = {}    # txid -> list of output dicts
        self.address_index = {}      # address -> {(txid, vout), ...}
        self.blocks_by_hash = {}   # hash -> Block
        self.create_genesis()

    # ---------- wallets ----------

    def create_wallet(self, name=None):
        wallet = Wallet.create(name=name)
        # If a wallet password is configured (encrypted-wallet mode), store new
        # wallets encrypted at rest while keeping the keypair usable in memory.
        from .wallet_crypto import get_password, is_encrypted, encrypt_secret
        pw = get_password()
        if pw and not is_encrypted(wallet.secret):
            wallet.secret = encrypt_secret(wallet.secret, pw)
        self.wallets[wallet.address] = wallet
        return wallet

    def get_wallet(self, address=None, name=None):
        if address is not None:
            if address not in self.wallets:
                raise ValueError("unknown wallet address: %s" % address)
            return self.wallets[address]
        if name is not None:
            for wallet in self.wallets.values():
                if wallet.name == name:
                    return wallet
            raise ValueError("unknown wallet name: %s" % name)
        raise ValueError("specify an address or a name")

    # ---------- UTXO / balances ----------

    def get_balance(self, address):
        total = 0
        for (txid, vout) in self.address_index.get(address, ()):
            outs = self.unspent.get(txid)
            if outs and vout < len(outs) and outs[vout] is not None:
                total += outs[vout]["value"]
        return total

    def _add_tx_outputs(self, block):
        """Record the outputs of every transaction in a mined block."""
        for tx in block.transactions:
            tx_id = tx.txid()
            outs = self.unspent.setdefault(tx_id, [])
            for i, (addr, val) in enumerate(tx.outputs):
                outs.append({"vout": i, "address": addr, "value": val})

    def _block_reward(self, height):
        """Block reward at a given height, with halving."""
        if height <= 0:
            return self.initial_supply
        base = int(self.config.get("block_reward", 50))
        interval = int(self.config.get("halving_interval", 0))
        if interval > 0:
            halvings = height // interval
            if halvings >= 64:
                return 0
            return base >> halvings
        return base

    def _rebuild_address_index(self):
        self.address_index = {}
        for txid, outs in self.unspent.items():
            for o in outs:
                if o is None:
                    continue
                self.address_index.setdefault(o["address"], set()).add((txid, o["vout"]))

    # ---------- transactions ----------

    def create_transaction(self, sender, recipient, amount, fee=0):
        if amount <= 0:
            raise ValueError("amount must be positive")
        if fee < 0:
            raise ValueError("fee must be non-negative")
        if sender == recipient:
            raise ValueError("sender and recipient must be different")
        sender_w = self.get_wallet(address=sender)
        # recipient can be any address string (not required to be a local wallet)
        recipient_addr = recipient
        if isinstance(recipient, Wallet):
            recipient_addr = recipient.address
        else:
            try:
                recipient_addr = self.get_wallet(address=recipient).address
            except ValueError:
                recipient_addr = str(recipient)
        needed = amount + fee

        # select the sender's UTXOs (oldest first) that are not already
        # claimed by a pending transaction and have positive value
        utxos = []
        for (txid, vout) in self.address_index.get(sender_w.address, ()):
            if (txid, vout) in self.pending_spent:
                continue
            outs = self.unspent.get(txid)
            if not outs or vout >= len(outs) or outs[vout] is None:
                continue
            if outs[vout]["value"] <= 0:
                continue
            utxos.append((txid, vout, outs[vout]["value"]))
        utxos.sort()
        # A transaction must fit in one block, so cap its inputs. Spending
        # lots of small coins (e.g. many 50-ODC coinbases) needs too many
        # inputs for one transaction; reject before signing instead of
        # building a transaction that can never be mined.
        max_bytes = int(self.config.get("block_max_bytes", 1_000_000))
        max_inputs = max(1, (max_bytes - 78 - 10 - 68) // 148)
        selected = []
        total = 0
        for (txid, vout, value) in utxos:
            if total >= needed:
                break
            if len(selected) >= max_inputs:
                raise ValueError(
                    "amount too large for one transaction: %s needs more "
                    "than %d inputs (block limit is %d bytes). Send a "
                    "smaller amount, or split it into several sends."
                    % (sender_w.address, max_inputs, max_bytes))
            selected.append((txid, vout))
            total += value
        if total < needed:
            raise ValueError(
                "insufficient funds in %s (have %s, need %s)"
                % (sender_w.address, self.get_balance(sender_w.address), needed)
            )

        # NOTE: unspent is NOT mutated here. The selected inputs are only
        # claimed in pending_spent; they leave unspent when a block
        # containing this tx is committed (see mine()/add_block()).

        # outputs: recipient gets `amount`, sender gets change, fee is the
        # difference between inputs and outputs
        change = total - amount - fee
        outputs = [(recipient_addr, amount)]
        if change > 0:
            outputs.append((sender_w.address, change))
        inputs = [{"txid": t, "vout": v} for (t, v) in selected]
        tx = Transaction(inputs=inputs, outputs=outputs, fee=fee)

        # sign each input with the pubkey of the address that owns it
        sighash = tx.sighash()
        kp = sender_w.require_keypair()
        for i, inp in enumerate(tx.inputs):
            inp["pubkey"] = kp.pubkey_hex()
            inp["sig"] = kp.sign(sighash)

        if not self.admit_to_mempool(tx):
            raise ValueError("mempool full: fee rate too low to enter")
        return tx

    # ---------- blocks / mining ----------

    def _get_miner_wallet(self):
        if self.miner in self.wallets:
            return self.wallets[self.miner]
        try:
            return self.get_wallet(name=self.miner)
        except ValueError:
            return self.create_wallet(name=self.miner)

    def prepare_mine(self):
        """Select transactions and build an unmined block candidate.

        Returns (block, selected_txs). The caller should mine the block's PoW
        (CPU-bound) outside any mutation lock, then call commit_mined_block().
        """
        if not self.chain:
            raise ValueError("chain is empty")
        self.expire_pending()
        miner = self._get_miner_wallet()

        max_bytes = int(self.config.get("block_max_bytes", 1_000_000))
        # reserve rough room for coinbase (2 outputs: reward + unique marker)
        coinbase_reserve = 10 + 34 * 2
        budget = max_bytes - coinbase_reserve

        # fee-rate first, absolute fee tiebreaker; skip txs that don't fit
        selected, total_bytes = [], 0
        for tx in sorted(self.pending, key=lambda t: (t.fee_rate(), t.fee), reverse=True):
            sz = tx.byte_size()
            if total_bytes + sz > budget:
                continue                  # skip, keep looking for smaller txs
            selected.append(tx)
            total_bytes += sz

        total_fees = sum(tx.fee for tx in selected)
        block_index = len(self.chain)
        reward = self._block_reward(block_index)
        coinbase_outputs = [(miner.address, reward + total_fees)]
        coinbase_outputs.append(("odc_cb_block_%d" % block_index, 0))
        coinbase = Transaction([], coinbase_outputs, 0)
        block = Block(
            index=block_index,
            timestamp=time.time(),
            transactions=selected + [coinbase],
            previous_hash=self.chain[-1].hash,
        )
        return block, selected

    def commit_mined_block(self, block, selected):
        """Validate and commit an already-mined block. Raises if the tip moved
        or the block is no longer valid (e.g. a selected tx was spent)."""
        if not self.chain:
            raise ValueError("chain is empty")
        if block.previous_hash != self.chain[-1].hash or block.index != len(self.chain):
            raise ValueError("chain tip moved while mining; try again")
        utxo = {k: [dict(o) if o else None for o in v] for k, v in self.unspent.items()}
        self.validate_block(block, utxo)
        self.chain.append(block)
        self.blocks_by_hash[block.hash] = block
        self.unspent = utxo
        self._rebuild_address_index()

        mined_ids = {tx.txid() for tx in selected}
        self.pending = [tx for tx in self.pending if tx.txid() not in mined_ids]
        self._rebuild_pending()
        self.adjust_difficulty()
        return block

    def mine(self):
        block, selected = self.prepare_mine()
        block.mine(self.target)
        return self.commit_mined_block(block, selected)

    def create_genesis(self):
        addr = self.config.get("genesis_address", "odc_genesis")
        coinbase = Transaction([], [(addr, self.initial_supply)], 0)
        block = Block(
            index=0,
            timestamp=float(self.config.get("genesis_timestamp", 1700000000)),
            transactions=[coinbase],
            previous_hash=ZERO_HASH,
        )
        block.mine(self.target)
        self.chain.append(block)
        self.blocks_by_hash = {block.hash: block}
        self._add_tx_outputs(block)
        self._rebuild_address_index()

    # ---------- difficulty adjustment ----------

    def _initial_target(self):
        if "target" in self.config:
            return int(self.config["target"], 16)
        difficulty = int(self.config.get("difficulty", 2))
        return int("0" * difficulty + "f" * (64 - difficulty), 16)

    def _reset_target(self):
        self.target = self._initial_target()

    def _adjust_target_for(self, chain, index):
        """Adjust self.target based on the interval ending at `index` (0-based)."""
        if getattr(self, "_legacy_pow", False):
            return
        interval = self.adjust_interval
        if interval <= 0 or (index + 1) % interval != 0:
            return
        start = index + 1 - interval
        if start < 0:
            return
        actual = chain[index].timestamp - chain[start].timestamp
        target_time = interval * self.block_time
        if target_time <= 0:
            return
        ratio = max(0.25, min(4.0, actual / target_time))
        self.target = int(self.target * ratio)

    def adjust_difficulty(self):
        self._adjust_target_for(self.chain, len(self.chain) - 1)

    # ---------- validation ----------

    def validate_tx(self, tx, utxo, pending_spent=None, commit=True):
        """Validate a transaction against utxo. Raises ValueError on any
        invalidity. With commit=True (block validation) the effects are
        applied to utxo; with commit=False (mempool checks) utxo is left
        untouched, so pending txs never spend confirmed outputs early."""
        max_bytes = int(self.config.get("block_max_bytes", 1_000_000))
        limit = max_bytes - 78          # leave room for the coinbase
        if tx.inputs:
            max_inputs = max(1, (limit - 10 - 68) // 148)
            if tx.byte_size() > limit:
                raise ValueError(
                    "transaction too large: about %d bytes, block limit is "
                    "%d bytes (max ~%d inputs per transaction)"
                    % (tx.byte_size(), max_bytes, max_inputs))
        total_in = 0
        seen = set()
        # The sighash and txid do not depend on which input is being
        # verified; compute them once. Recomputing per input was O(n^2) on
        # transactions with thousands of inputs and froze the node.
        sighash = tx.sighash()
        tid = tx.txid()
        for inp in tx.inputs:
            key = (inp["txid"], inp["vout"])
            outs = utxo.get(inp["txid"], [])
            if inp["vout"] >= len(outs) or outs[inp["vout"]] is None:
                raise ValueError("missing/spent utxo")
            u = outs[inp["vout"]]
            if u["address"] != address_from_pubkey(inp["pubkey"]):
                raise ValueError("pubkey mismatch")
            if not verify(inp["pubkey"], sighash, inp["sig"]):
                raise ValueError("bad sig")
            if pending_spent is not None and key in pending_spent:
                raise ValueError("double-spend: input already claimed by a pending tx")
            if key in seen:
                raise ValueError("double-spend: input repeated in same tx")
            seen.add(key)
            total_in += u["value"]
            if commit:
                utxo[inp["txid"]][inp["vout"]] = None     # mark spent
        if total_in < sum(v for _, v in tx.outputs) + tx.fee:
            raise ValueError("insufficient input")
        if commit:
            utxo[tid] = [{"vout": i, "address": a, "value": v}
                         for i, (a, v) in enumerate(tx.outputs)]
        return total_in

    def validate_block(self, block, utxo):
        """Mutate utxo. Raise ValueError on any invalidity. (genesis-aware)"""
        if block.index == 0:
            if block.previous_hash != ZERO_HASH:
                raise ValueError("genesis prev")
            if block.compute_hash() != block.hash:
                raise ValueError("genesis hash")
            if int(block.hash, 16) >= self.target:
                raise ValueError("genesis PoW")
            cb = block.transactions[0]
            if cb.inputs or sum(v for _, v in cb.outputs) != self.initial_supply:
                raise ValueError("genesis coinbase")
            utxo[cb.txid()] = [{"vout": i, "address": a, "value": v}
                               for i, (a, v) in enumerate(cb.outputs)]
            return

        if block.compute_hash() != block.hash:
            raise ValueError("bad hash")
        if int(block.hash, 16) >= self.target:
            raise ValueError("insufficient PoW")
        if merkle_root([tx.txid() for tx in block.transactions]) != block.merkle_root:
            raise ValueError("merkle_root mismatch")

        max_bytes = int(self.config.get("block_max_bytes", 1_000_000))
        body = sum(tx.byte_size() for tx in block.transactions) + 10
        if body > max_bytes:
            raise ValueError("block too large: %d > %d" % (body, max_bytes))

        for tx in block.transactions[:-1]:           # user txs
            self.validate_tx(tx, utxo)

        # coinbase last, exact reward
        cb = block.transactions[-1]
        if cb.inputs:
            raise ValueError("coinbase has inputs")
        expected = self._block_reward(block.index) + sum(tx.fee for tx in block.transactions[:-1])
        if sum(v for _, v in cb.outputs) != expected:
            raise ValueError("bad reward")
        utxo[cb.txid()] = [{"vout": i, "address": a, "value": v}
                           for i, (a, v) in enumerate(cb.outputs)]

    def _replay(self, chain):
        try:
            return self._replay_with_adjustment(chain)
        except ValueError as e:
            if "PoW" in str(e):
                # Legacy chain mined at static config target (before
                # difficulty-adjustment replay was fixed). Fall back.
                return self._replay_legacy(chain)
            raise

    def _replay_with_adjustment(self, chain):
        utxo = {}
        prev = ZERO_HASH
        self._reset_target()
        self._legacy_pow = False
        for b in chain:
            if b.previous_hash != prev:
                raise ValueError("chain break at %d" % b.index)
            self.validate_block(b, utxo)
            prev = b.hash
            self._adjust_target_for(chain, b.index)
        return utxo

    def _replay_legacy(self, chain):
        """Replay using static config target (legacy chain mined before
        difficulty-adjustment replay was enforced)."""
        utxo = {}
        prev = ZERO_HASH
        self._reset_target()
        self._legacy_pow = True
        for b in chain:
            if b.previous_hash != prev:
                raise ValueError("chain break at %d" % b.index)
            self.validate_block(b, utxo)
            prev = b.hash
        return utxo

    def verify(self):
        self.unspent = self._replay(self.chain)

    # ---------- fork choice / add_block ----------

    def _build_candidate(self, new_tip):
        main = {b.hash for b in self.chain}
        path = [new_tip]
        cur = self.blocks_by_hash.get(new_tip.previous_hash)
        while cur is not None and cur.hash not in main:
            path.append(cur)
            if cur.index == 0:
                return None
            cur = self.blocks_by_hash.get(cur.previous_hash)
        if cur is None:
            return None
        return self.chain[:cur.index + 1] + list(reversed(path))

    def add_block(self, block):
        """Returns: 'known' | 'tip' | 'reorg' | 'orphan' | 'sidechain' | 'invalid'."""
        if block.hash in self.blocks_by_hash:
            return 'known'
        if block.index == 0:
            return 'invalid'
        parent = self.blocks_by_hash.get(block.previous_hash)
        if parent is None:
            return 'orphan'
        if parent.index != block.index - 1:
            return 'invalid'
        if block.compute_hash() != block.hash:
            return 'invalid'
        if int(block.hash, 16) >= self.target:
            if (not getattr(self, '_legacy_pow', False)
                    and int(block.hash, 16) < self._initial_target()):
                # Legacy chain mined at static config target. Switch to legacy.
                self._legacy_pow = True
                self._reset_target()
            else:
                return 'invalid'

        # extends tip -> validate against a copy, commit on success
        if block.previous_hash == self.chain[-1].hash:
            utxo = {k: [dict(o) if o else None for o in v]
                    for k, v in self.unspent.items()}
            try:
                self.validate_block(block, utxo)
            except ValueError:
                return 'invalid'
            self.chain.append(block)
            self.blocks_by_hash[block.hash] = block
            self.unspent = utxo
            self._rebuild_address_index()
            self._rebuild_pending()
            self.adjust_difficulty()
            return 'tip'

        # sidechain / reorg candidate
        self.blocks_by_hash[block.hash] = block
        candidate = self._build_candidate(block)
        if candidate is None or len(candidate) <= len(self.chain):
            return 'sidechain'
        try:
            utxo = self._replay(candidate)
        except ValueError:
            return 'invalid'
        self.chain = candidate
        self.unspent = utxo
        self._rebuild_address_index()
        self.blocks_by_hash = {b.hash: b for b in self.chain}
        self._rebuild_pending()
        return 'reorg'

    def _note_pending(self, tx):
        self.pending_added_at.setdefault(tx.txid(), time.time())

    def admit_to_mempool(self, tx):
        """Try to add tx. Returns True if admitted, False if mempool is full
        and tx is at-or-below the worst existing fee rate."""
        max_txs = int(self.config.get("mempool_max_txs", 500))
        key = (tx.fee_rate(), tx.fee)

        if len(self.pending) >= max_txs:
            worst = min(self.pending, key=lambda t: (t.fee_rate(), t.fee))
            if key <= (worst.fee_rate(), worst.fee):
                return False                       # full and tx is not better
            self._remove_from_mempool(worst)       # evict lowest rate

        self.pending.append(tx)
        for inp in tx.inputs:
            self.pending_spent.add((inp["txid"], inp["vout"]))
        self._note_pending(tx)
        return True

    def _remove_from_mempool(self, tx):
        tid = tx.txid()
        self.pending = [t for t in self.pending if t.txid() != tid]
        for inp in tx.inputs:
            self.pending_spent.discard((inp["txid"], inp["vout"]))
        self.pending_added_at.pop(tid, None)

    def _rebuild_pending(self, now=None):
        """Revalidate pending txs against the current unspent set, dropping
        expired and now-invalid txs; rebuild pending_spent. Validation is
        non-committing so confirmed UTXOs are never touched by the mempool."""
        if now is None:
            now = time.time()
        valid, spent = [], set()
        for tx in self.pending:
            tid = tx.txid()
            added = self.pending_added_at.get(tid)
            if added is None:
                added = now
            if self.mempool_ttl > 0 and now - added >= self.mempool_ttl:
                continue    # expired: drop from mempool
            try:
                self.validate_tx(tx, self.unspent, spent, commit=False)
            except ValueError:
                continue
            valid.append(tx)
            for inp in tx.inputs:
                spent.add((inp["txid"], inp["vout"]))
        max_txs = int(self.config.get("mempool_max_txs", 500))
        if len(valid) > max_txs:
            valid.sort(key=lambda t: (t.fee_rate(), t.fee), reverse=True)
            valid = valid[:max_txs]
        self.pending = valid
        self.pending_spent = {
            (inp["txid"], inp["vout"]) for tx in valid for inp in tx.inputs
        }
        self.pending_added_at = {
            tx.txid(): self.pending_added_at.get(tx.txid(), now) for tx in valid
        }

    def expire_pending(self, now=None):
        """Drop pending txs older than mempool_ttl seconds (config
        mempool_ttl_seconds, default 86400). Returns dropped txids."""
        if now is None:
            now = time.time()
        before = {tx.txid() for tx in self.pending}
        self._rebuild_pending(now=now)
        after = {tx.txid() for tx in self.pending}
        return sorted(before - after)

    def prune_mempool(self):
        """Periodic cleanup: expiry + revalidation. Returns dropped txids."""
        return self.expire_pending()

    # ---------- persistence ----------

    def wallets_path_for(self, path):
        path = Path(path)
        return path.with_name("wallets.json")

    def to_dict(self, include_wallets=True):
        data = {
            "config": self.config,
            "chain": [b.to_dict() for b in self.chain],
            "pending": [tx.to_dict() for tx in self.pending],
            "pending_added_at": dict(self.pending_added_at),
        }
        if include_wallets:
            data["wallets"] = [w.to_dict() for w in self.wallets.values()]
        else:
            data["wallets"] = []
            data["wallets_file"] = "wallets.json"
        return data

    def save_wallets(self, path):
        path = Path(path)
        wpath = self.wallets_path_for(path)
        wpath.parent.mkdir(parents=True, exist_ok=True)
        tmp = wpath.with_suffix(wpath.suffix + ".tmp")
        payload = {"version": 1, "wallets": [w.to_dict() for w in self.wallets.values()]}
        tmp.write_text(json.dumps(payload, indent=2))
        os.replace(str(tmp), str(wpath))
        try:
            os.chmod(wpath, 0o600)
        except Exception:
            pass
        return wpath

    def save(self, path):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Save wallets separately (private keys must not live in blockchain.json).
        self.save_wallets(path)
        tmp = path.with_suffix(path.suffix + ".tmp")
        data = json.dumps(self.to_dict(include_wallets=False), indent=2)
        tmp.write_text(data)
        os.replace(str(tmp), str(path))
        try:
            os.chmod(path, 0o600)
        except Exception:
            pass

    @classmethod
    def load(cls, path):
        path = Path(path)
        data = json.loads(path.read_text())
        # Load wallets from separate wallets.json (preferred) or legacy blockchain.json.
        wpath = path.with_name("wallets.json")
        wallet_data = None
        if wpath.exists():
            try:
                wallet_data = json.loads(wpath.read_text())
            except Exception:
                wallet_data = None
        if isinstance(wallet_data, dict) and isinstance(wallet_data.get("wallets"), list):
            data = dict(data)
            data["wallets"] = wallet_data["wallets"]
        elif isinstance(wallet_data, list):
            data = dict(data)
            data["wallets"] = wallet_data
        else:
            # legacy: wallets inside blockchain.json
            data = dict(data)
            data.setdefault("wallets", [])
        chain = cls.from_dict(data)
        repaired_from = getattr(chain, "_repaired_from_len", None)
        if repaired_from is not None and repaired_from != len(chain.chain):
            try:
                backup = path.with_suffix(".corrupt-%d.json" % int(time.time()))
                backup.write_text(json.dumps(data))
            except Exception:
                pass
            chain.save(path)
        # Auto-migrate legacy wallets out of blockchain.json.
        if (not wpath.exists()) and data.get("wallets"):
            try:
                chain.save(path)
            except Exception:
                pass
        return chain

    @classmethod
    def from_dict(cls, data):
        chain = cls.__new__(cls)
        config = data["config"]
        chain.config = config
        chain.name = config.get("name", "Odicoin")
        chain.symbol = config.get("symbol", "ODC")
        if "target" in config:
            chain.target = int(config["target"], 16)
        else:
            difficulty = int(config.get("difficulty", 2))
            chain.target = int("0" * difficulty + "f" * (64 - difficulty), 16)
        chain.block_reward = int(config.get("block_reward", 50))
        chain.initial_supply = int(config.get("initial_supply", 1000000))
        chain.miner = config.get("miner", "miner")
        chain.block_time = int(config.get("block_time", 30))
        chain.adjust_interval = int(config.get("adjust_interval", 60))
        chain.mempool_ttl = int(config.get("mempool_ttl_seconds", 86400))
        chain.wallets = {w["address"]: Wallet.from_dict(w) for w in data.get("wallets", [])}
        chain.chain = [Block.from_dict(b) for b in data["chain"]]
        chain.pending = [Transaction.from_dict(t) for t in data["pending"]]
        chain.unspent = {}
        # rebuild utxo by replaying the chain (never trust the file)
        try:
            chain.unspent = chain._replay(chain.chain)
        except ValueError:
            # Corrupted/partially-written chain file: keep a backup and
            # truncate to the longest valid prefix so the node can recover.
            import shutil, time as _time
            bad = list(chain.chain)
            repaired = None
            for end in range(len(bad), 0, -1):
                try:
                    utxo = chain._replay(bad[:end])
                    repaired = (bad[:end], utxo)
                    break
                except ValueError:
                    continue
            if repaired is None:
                raise
            chain.chain, chain.unspent = repaired
            # best-effort backup of corrupted source handled by caller if path known
            chain._repaired_from_len = len(bad)
        chain._rebuild_address_index()
        chain.pending_spent = set()
        chain.pending_added_at = {
            str(k): float(v) for k, v in data.get("pending_added_at", {}).items()
        }
        chain.blocks_by_hash = {b.hash: b for b in chain.chain}
        if not hasattr(chain, "_legacy_pow"):
            chain._legacy_pow = False
        chain._rebuild_pending()
        return chain
