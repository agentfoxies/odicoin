"""Payment protocol for Odicoin: BIP21-style URIs and merchant invoices.

Invoice lifecycle: created -> pending -> confirming -> paid (or expired).
"""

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
                 label=None, memo=None, expires_at=None, created_at=None):
        self.id = invoice_id
        self.address = address
        self.secret = secret
        self.amount = int(amount)
        self.label = label
        self.memo = memo
        self.created_at = created_at or time.time()
        self.expires_at = expires_at

    def to_dict(self):
        return {
            "id": self.id, "address": self.address, "amount": self.amount,
            "label": self.label, "memo": self.memo,
            "created_at": self.created_at, "expires_at": self.expires_at,
        }

    @classmethod
    def from_dict(cls, d):
        data = dict(d)
        if "id" in data and "invoice_id" not in data:
            data["invoice_id"] = data.pop("id")
        data.setdefault("secret", None)
        return cls(**data)


class InvoiceStore:
    def __init__(self, path):
        self.path = Path(path)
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
            {"invoices": [inv.to_dict() for inv in self.invoices.values()]}, indent=2))

    def create(self, amount, label=None, memo=None, expires_at=None):
        kp = KeyPair.generate()
        inv = Invoice(
            invoice_id=secrets.token_hex(8),
            address=kp.address(),
            secret=kp.secret_hex(),
            amount=amount, label=label, memo=memo, expires_at=expires_at,
        )
        self.invoices[inv.id] = inv
        self.save()
        return inv

    def get(self, invoice_id):
        return self.invoices.get(invoice_id)

    def all(self):
        return list(self.invoices.values())


def find_payment(chain, address, amount, min_confirmations=1):
    """Scan chain for an output paying `address` at least `amount`."""
    # fast path: unspent
    for txid, outs in chain.unspent.items():
        for o in outs:
            if o is None:
                continue
            if o["address"] == address and o["value"] >= amount:
                block = chain.blocks_by_hash.get(txid)
                if block is None:
                    continue
                confs = len(chain.chain) - block.index
                if confs >= min_confirmations:
                    return {"txid": txid, "vout": o["vout"],
                            "block_index": block.index,
                            "confirmations": confs, "amount": o["value"]}

    # slow path: full scan (covers spent outputs)
    for block in chain.chain:
        confs = len(chain.chain) - block.index
        if confs < min_confirmations:
            continue
        for tx in block.transactions:
            tid = tx.txid()
            for i, (addr, val) in enumerate(tx.outputs):
                if addr == address and val >= amount:
                    return {"txid": tid, "vout": i, "block_index": block.index,
                            "confirmations": confs, "amount": val}

    # mempool (only when min_confirmations == 0)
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
        if find_payment(chain, invoice.address, invoice.amount, 1) is None:
            return {"status": "expired", "invoice": invoice.to_dict()}

    payment = find_payment(chain, invoice.address, invoice.amount, 1)
    if payment is None:
        return {"status": "pending", "invoice": invoice.to_dict()}
    if payment["confirmations"] >= min_confirmations:
        return {"status": "paid", "invoice": invoice.to_dict(), "payment": payment}
    return {"status": "confirming", "invoice": invoice.to_dict(), "payment": payment}