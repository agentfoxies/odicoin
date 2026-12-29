"""Payment protocol for Odicoin: BIP21-style URIs and merchant invoices."""

import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode, parse_qs

from .core import KeyPair, Wallet


URI_RE = re.compile(r'^odc:(?P<address>odc_[A-Za-z0-9]+)(?:\?(?P<query>.*))?$')


def build_uri(address, amount=None, label=None, memo=None, expires_at=None):
    params = {}
    if amount is not None:
        params["amount"] = str(amount)
    if label:
        params["label"] = label
    if memo:
        params["memo"] = memo
    if expires_at:
        params["expires"] = str(int(expires_at))
    q = ("?" + urlencode(params)) if params else ""
    return f"odc:{address}{q}"


def parse_uri(uri):
    m = URI_RE.match(uri.strip())
    if not m:
        raise ValueError(f"not an odc: URI: {uri!r}")
    out = {"address": m.group("address")}
    if m.group("query"):
        p = parse_qs(m.group("query"))
        if "amount" in p:
            out["amount"] = int(float(p["amount"][0]))
        for k in ("label", "memo"):
            if k in p:
                out[k] = p[k][0]
        if "expires" in p:
            out["expires"] = int(p["expires"][0])
    return out


class Invoice:
    def __init__(self, invoice_id, address, secret=None, amount=0,
                 label=None, memo=None, expires_at=None, created_at=None, index=None):
        self.id = invoice_id
        self.address = address
        self.secret = secret
        self.amount = int(amount)
        self.label = label
        self.memo = memo
        self.created_at = created_at or time.time()
        self.expires_at = expires_at
        self.index = index

    def to_dict(self):
        d = {
            "id": self.id, "address": self.address, "amount": self.amount,
            "label": self.label, "memo": self.memo,
            "created_at": self.created_at, "expires_at": self.expires_at,
        }
        if self.index is not None:
            d["index"] = self.index
        return d

    @classmethod
    def from_dict(cls, d):
        data = dict(d)
        if "id" in data and "invoice_id" not in data:
            data["invoice_id"] = data.pop("id")
        data.setdefault("secret", None)
        data.setdefault("index", None)
        return cls(**data)


class InvoiceStore:
    def __init__(self, path, merchant_address=None, merchant_pubkey_hex=None,
                 hd_state_path=None):
        self.path = Path(path)
        self.merchant_address = merchant_address
        self.merchant_pubkey_hex = merchant_pubkey_hex
        self.hd_state_path = Path(hd_state_path) if hd_state_path else None
        self.invoices = {}
        if self.path.exists():
            try:
                for d in json.loads(self.path.read_text()).get("invoices", []):
                    inv = Invoice.from_dict(d)
                    self.invoices[inv.id] = inv
            except (json.JSONDecodeError, OSError, KeyError):
                pass

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(
            {"invoices": [inv.to_dict() for inv in self.invoices.values()]},
            indent=2))

    def _next_index(self) -> int:
        state = {}
        if self.hd_state_path and self.hd_state_path.exists():
            try:
                state = json.loads(self.hd_state_path.read_text())
            except (json.JSONDecodeError, OSError):
                state = {}
        idx = int(state.get("next_index", 0))
        for inv in self.invoices.values():
            if inv.index is not None and inv.index >= idx:
                idx = inv.index + 1
        state["next_index"] = idx + 1
        if self.hd_state_path:
            self.hd_state_path.parent.mkdir(parents=True, exist_ok=True)
            self.hd_state_path.write_text(json.dumps(state, indent=2))
        return idx

    def create(self, amount, label=None, memo=None, expires_at=None):
        if self.merchant_pubkey_hex:
            from .hd import derive_child_address
            index = self._next_index()
            address = derive_child_address(self.merchant_pubkey_hex, index)
            secret = None
        elif self.merchant_address:
            index = None
            address = self.merchant_address
            secret = None
        else:
            kp = KeyPair.generate()
            index = None
            address = kp.address()
            secret = kp.secret_hex()
        inv = Invoice(
            invoice_id=secrets.token_hex(8),
            address=address, secret=secret, amount=amount,
            label=label, memo=memo, expires_at=expires_at, index=index,
        )
        self.invoices[inv.id] = inv
        self.save()
        return inv

    def get(self, invoice_id):
        return self.invoices.get(invoice_id)

    def all(self):
        return list(self.invoices.values())


def find_payment(chain, address, amount, min_confirmations=1, since_time=None):
    for txid, outs in chain.unspent.items():
        for o in outs:
            if o is None:
                continue
            if o["address"] == address and o["value"] >= amount:
                block = chain.blocks_by_hash.get(txid)
                if block is None:
                    continue
                if since_time is not None and block.timestamp < since_time:
                    continue
                confs = len(chain.chain) - block.index
                if confs >= min_confirmations:
                    return {"txid": txid, "vout": o["vout"],
                            "block_index": block.index,
                            "confirmations": confs, "amount": o["value"]}

    for block in chain.chain:
        if since_time is not None and block.timestamp < since_time:
            continue
        confs = len(chain.chain) - block.index
        if confs < min_confirmations:
            continue
        for tx in block.transactions:
            tid = tx.txid()
            for i, (addr, val) in enumerate(tx.outputs):
                if addr == address and val >= amount:
                    return {"txid": tid, "vout": i, "block_index": block.index,
                            "confirmations": confs, "amount": val}

    if min_confirmations == 0:
        for tx in chain.pending:
            tid = tx.txid()
            for i, (addr, val) in enumerate(tx.outputs):
                if addr == address and val >= amount:
                    return {"txid": tid, "vout": i, "block_index": None,
                            "confirmations": 0, "amount": val}
    return None


def invoice_status(chain, invoice, min_confirmations=1):
    if invoice.expires_at and time.time() > invoice.expires_at:
        if find_payment(chain, invoice.address, invoice.amount, 1,
                        since_time=invoice.created_at) is None:
            return {"status": "expired", "invoice": invoice.to_dict()}

    payment = find_payment(chain, invoice.address, invoice.amount, 1,
                           since_time=invoice.created_at)
    if payment is None:
        return {"status": "pending", "invoice": invoice.to_dict()}
    if payment["confirmations"] >= min_confirmations:
        return {"status": "paid", "invoice": invoice.to_dict(), "payment": payment}
    return {"status": "confirming", "invoice": invoice.to_dict(), "payment": payment}
