"""HTTP server: invoice API + minimal POS page (stdlib only)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .payments import build_uri, invoice_status


POS_HTML = """<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Odicoin POS</title>
<style>
 body{font-family:sans-serif;max-width:640px;margin:40px auto;padding:20px}
 .box{border:1px solid #ddd;border-radius:8px;padding:20px;margin:20px 0}
 .amount{font-size:2em;font-weight:bold}
 .mono{font-family:monospace;word-break:break-all;padding:10px;background:#f5f5f5;border-radius:4px}
 .status{padding:10px;border-radius:4px;margin:10px 0}
 .pending{background:#fff3cd}.confirming{background:#cfe2ff}
 .paid{background:#d1e7dd}.expired{background:#f8d7da}
 input,button{padding:8px;font-size:1em}
</style></head><body>
<h1>Odicoin POS</h1>
<div><h2>Create invoice</h2>
 Amount (ODC): <input id="amount" type="number" value="1" min="1">
 <button onclick="createInvoice()">Create</button></div>
<div id="invoice" style="display:none">
 <h2>Invoice <code id="inv-id"></code></h2>
 <div class="box"><div class="amount"><span id="inv-amount"></span> ODC</div>
  <div class="mono" id="inv-address"></div>
  <div class="mono" id="inv-uri" style="font-size:.9em"></div></div>
 <div class="status" id="inv-status"></div></div>
<script>
let cur=null;
async function createInvoice(){
 const amount=parseFloat(document.getElementById('amount').value);
 if(isNaN(amount)||amount<=0){alert('Enter a positive number');return;}
 const r=await fetch('/invoices',{method:'POST',
  headers:{'Content-Type':'application/json'},
  body:JSON.stringify({amount:amount})});
 const d=await r.json();
 if(!r.ok){alert(d.error||'error');return;}
 cur=d.id;
 document.getElementById('invoice').style.display='block';
 document.getElementById('inv-id').textContent=d.id;
 document.getElementById('inv-amount').textContent=d.amount;
 document.getElementById('inv-address').textContent=d.address;
 document.getElementById('inv-uri').textContent=d.uri;
 pollStatus();}
async function pollStatus(){
 if(!cur)return;
 const r=await fetch('/invoices/'+cur); const d=await r.json();
 const el=document.getElementById('inv-status');
 el.className='status '+d.status;
 el.textContent=d.status.toUpperCase()+(d.payment?
  ` (${d.payment.confirmations} conf)`:'' ); 
 if(d.status!=='paid'&&d.status!=='expired') setTimeout(pollStatus,2000);}
</script></body></html>"""


class PaymentHTTPHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _chain(self):
        """Return the chain from chain_file, re-reading only when the file
        changed. Replaying a large chain takes several seconds, and the POS
        polls every 2 seconds."""
        cf = getattr(self.server, "chain_file", None)
        if not cf:
            return self.server.chain
        p = Path(cf)
        try:
            st = p.stat()
        except OSError:
            return getattr(self.server, "chain_cache", None) or self.server.chain
        key = (st.st_mtime_ns, st.st_size)
        cached = getattr(self.server, "chain_cache", None)
        if cached is not None and key == getattr(self.server, "chain_cache_key", None):
            return cached
        with self.server.chain_lock:
            cached = getattr(self.server, "chain_cache", None)
            if cached is not None and key == getattr(self.server, "chain_cache_key", None):
                return cached
            try:
                from .core import Blockchain
                fresh = Blockchain.from_dict(json.loads(p.read_text()))
            except (json.JSONDecodeError, OSError, ValueError):
                return cached or self.server.chain
            self.server.chain_cache = fresh
            self.server.chain_cache_key = key
            return fresh

    def _send(self, status, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/", "/pos"):
            return self._send(200, POS_HTML, "text/html; charset=utf-8")
        if path.startswith("/invoices/"):
            inv = self.server.store.get(path[len("/invoices/"):])
            if inv is None:
                return self._send(404, {"error": "not found"})
            return self._send(200, invoice_status(
                self._chain(), inv, self.server.min_confirmations))
        if path == "/invoices":
            chain = self._chain()
            return self._send(200, {"invoices": [
                invoice_status(chain, inv, self.server.min_confirmations)
                for inv in self.server.store.all()]})
        return self._send(404, {"error": "not found"})

    def do_POST(self):
        path = urlparse(self.path).path
        if path != "/invoices":
            return self._send(404, {"error": "not found"})
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            return self._send(400, {"error": "bad json"})
        amount = data.get("amount", 0)
        if amount is None:
            return self._send(400, {"error": "amount is required"})
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            return self._send(400, {"error": "amount must be an integer"})
        if amount <= 0:
            return self._send(400, {"error": "amount must be positive"})
        inv = self.server.store.create(
            amount=amount, label=data.get("label"), memo=data.get("memo"),
            expires_at=data.get("expires_at"))
        return self._send(201, {
            **inv.to_dict(),
            "uri": build_uri(inv.address, amount=inv.amount,
                             label=inv.label, memo=inv.memo,
                             expires_at=inv.expires_at),
            "status": "pending",
        })


def run_payment_server(chain, store, port=8080, min_confirmations=1, chain_file=None):
    server = ThreadingHTTPServer(("0.0.0.0", port), PaymentHTTPHandler)
    server.chain = chain
    server.store = store
    server.min_confirmations = min_confirmations
    server.chain_file = chain_file
    server.chain_cache = None
    server.chain_cache_key = None
    server.chain_lock = threading.Lock()
    print(f"Odicoin POS on http://0.0.0.0:{port}  (ctrl-c to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
