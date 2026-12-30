"""Local web dashboard: wallet, send, receive, merchant invoices (stdlib only).

Serves a small single-page UI plus a JSON API over HTTP. It never writes
blockchain.json itself: balances/node info come from the running node's
JSON-RPC, and send/mine/sweep build transactions against a cached on-disk
chain snapshot and submit them through the node's RPC. The node stays the
single writer of the chain, and restarting this web process does not drop
P2P peers.

HTTP API:
  GET  /                 dashboard page (same as /pos)
  GET  /api/state        node info + wallet balances
  POST /api/send         {sender, recipient, amount, fee} -> {txid, ...}
  POST /api/mine         mine one block via RPC -> {index, hash, nonce}
  POST /api/sweep        sweep paid invoice addresses to merchant, then mine
  GET  /invoices         invoices with payment status
  POST /invoices         {amount, label, memo} -> create an invoice
  GET  /invoices/<id>    status of one invoice
"""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from .core import Blockchain, KeyPair, Wallet
from .hd import derive_child_private
from .payments import InvoiceStore, build_uri, invoice_status
from .rpc import rpc_call


WEB_HTML = r"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Odicoin</title>
<style>
 *{box-sizing:border-box}
 body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;
   max-width:860px;margin:0 auto;padding:16px;background:#f4f6f8;color:#16181d}
 h1{margin:0;font-size:1.5em;letter-spacing:.2px}
 h2{margin:0 0 10px;font-size:1.1em}
 header{display:flex;justify-content:space-between;align-items:center;gap:10px;flex-wrap:wrap}
 .muted{color:#667085}.small{font-size:.86em}
 .mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;
   word-break:break-all;background:#f1f3f5;padding:8px 10px;border-radius:6px}
 .card{background:#fff;border:1px solid #e3e7ec;border-radius:10px;
   padding:16px;margin:12px 0;box-shadow:0 1px 2px rgba(16,24,40,.03)}
 .balance{font-size:1.55em;font-weight:700}
 .row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
 .row.between{justify-content:space-between}
 .grow{flex:1;min-width:160px}
 label{display:block;font-size:.83em;color:#555;margin:10px 0 4px}
 input,select,button{padding:9px 11px;font-size:1em;border-radius:7px;border:1px solid #cfd6de;
   background:#fff;color:#16181d;font-family:inherit}
 input:focus,select:focus{outline:2px solid #bfdbfe;border-color:#60a5fa}
 button{background:#2563eb;color:#fff;border-color:#2563eb;cursor:pointer;font-weight:600}
 button:hover:not(:disabled){filter:brightness(.96)}
 button.secondary{background:#fff;color:#16181d;border-color:#cfd6de;font-weight:500}
 button.small{padding:5px 9px;font-size:.85em}
 button:disabled{opacity:.5;cursor:default}
 .tabs{display:flex;gap:6px;margin:16px 0 4px;flex-wrap:wrap}
 .tabs button{background:#e9edf2;color:#333;border-color:#e9edf2}
 .tabs button.active{background:#2563eb;color:#fff;border-color:#2563eb}
 .badge{display:inline-block;padding:3px 9px;border-radius:999px;font-size:.78em;font-weight:700}
 .pending{background:#fff3cd;color:#7a5b00}.confirming{background:#cfe2ff;color:#0a3d91}
 .paid{background:#d1e7dd;color:#0f5132}.expired{background:#f8d7da;color:#842029}
 .msg{padding:10px 12px;border-radius:7px;margin-top:12px;display:none;font-size:.92em;word-break:break-word}
 .msg.ok{display:block;background:#d1e7dd;color:#0f5132}
 .msg.err{display:block;background:#f8d7da;color:#842029}
 .wallet-card{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center}
 .wallet-card + .wallet-card{margin-top:10px}
 .invoice-row{border-top:1px solid #eef1f4;padding:12px 0}
 .invoice-row:first-child{border-top:none}
 .err-text{color:#b02a37}
 .hint{font-size:.85em;color:#667085;margin-top:8px}
</style></head><body>
<header>
 <div>
  <h1>Odicoin <span class="muted" style="font-size:.55em;font-weight:500">ODC</span></h1>
  <div class="muted small" id="node-status" style="margin-top:4px">connecting...</div>
 </div>
 <div class="row">
  <button class="secondary" id="mine-btn" onclick="mineBlock()">Mine block</button>
  <button class="secondary" onclick="refreshState()">Refresh</button>
 </div>
</header>
<div id="global-msg" class="msg"></div>
<nav class="tabs">
 <button data-tab="wallet" onclick="showTab('wallet')">Wallet</button>
 <button data-tab="send" onclick="showTab('send')">Send</button>
 <button data-tab="receive" onclick="showTab('receive')">Receive</button>
 <button data-tab="merchant" onclick="showTab('merchant')">Merchant</button>
</nav>

<section id="tab-wallet" style="display:none">
 <div class="card">
  <div class="muted small">Total confirmed balance</div>
  <div class="balance"><span id="total-balance">-</span> <span class="muted small">ODC</span></div>
 </div>
 <div class="card">
  <h2>Create a new wallet</h2>
  <p class="muted small" style="margin-top:0">A wallet is your account: an address to receive ODC and the key to spend it. It is stored only in your own blockchain.json - back that file up.</p>
  <div class="row">
   <div style="flex:1;min-width:160px">
    <label for="new-wallet-name">Wallet name (optional)</label>
    <input id="new-wallet-name" maxlength="40" placeholder="e.g. alice" onkeydown="if(event.key==='Enter')createWallet()">
   </div>
   <button id="new-wallet-btn" onclick="createWallet()" style="align-self:flex-end">Create wallet</button>
  </div>
  <div id="wallet-msg" class="msg"></div>
 </div>
 <div id="wallets"></div>
</section>

<section id="tab-send" style="display:none">
 <div class="card">
  <h2>Send ODC</h2>
  <label for="send-from">From wallet</label>
  <select id="send-from" style="width:100%"></select>
  <label for="send-to">To address</label>
  <input id="send-to" style="width:100%" placeholder="odc_..." autocomplete="off" spellcheck="false">
  <div class="row" style="margin-top:2px">
   <div class="grow"><label for="send-amount">Amount (ODC)</label>
    <input id="send-amount" type="number" min="1" step="1" value="1" style="width:100%"></div>
   <div><label for="send-fee">Fee (ODC)</label>
    <input id="send-fee" type="number" min="0" step="1" value="1" style="width:110px"></div>
  </div>
  <div style="margin-top:14px"><button id="send-btn" onclick="sendTx()">Send</button></div>
  <div id="send-msg" class="msg"></div>
  <div id="pending-box" class="hint"></div>
 </div>
</section>

<section id="tab-receive" style="display:none">
 <div class="card">
  <h2>Receive ODC</h2>
  <label for="recv-wallet">Wallet</label>
  <select id="recv-wallet" onchange="renderReceive()" style="width:100%"></select>
  <div style="margin-top:14px" class="muted small">Your address</div>
  <div class="mono" id="recv-address" style="font-size:1.05em;margin-top:4px"></div>
  <div style="margin-top:8px"><button class="secondary" id="copy-recv" onclick="copyText(document.getElementById('recv-address').textContent, this)">Copy address</button></div>
  <div style="margin-top:14px" class="muted small">Payment URI</div>
  <div class="mono small" id="recv-uri" style="margin-top:4px"></div>
  <p class="hint">Share this address to receive ODC. Incoming payments appear in your balance after they are mined into a block.</p>
 </div>
</section>

<section id="tab-merchant" style="display:none">
 <div class="card">
  <h2>Merchant - new invoice</h2>
  <div id="merchant-note" class="hint" style="margin:-4px 0 8px"></div>
  <div class="row">
   <div class="grow"><label for="inv-amount">Amount (ODC)</label>
    <input id="inv-amount" type="number" min="1" step="1" value="1" style="width:100%"></div>
   <div class="grow"><label for="inv-label">Label (optional)</label>
    <input id="inv-label" style="width:100%" placeholder="coffee"></div>
  </div>
  <div style="margin-top:12px"><button id="inv-btn" onclick="createInvoice()">Create invoice</button></div>
  <div id="invoice-msg" class="msg"></div>
  <div id="new-invoice"></div>
 </div>
 <div class="card">
  <div class="row between">
   <h2 style="margin:0">Invoices</h2>
   <button class="secondary" id="sweep-btn" onclick="sweepPaid()">Sweep paid to merchant</button>
  </div>
  <div id="sweep-msg" class="msg"></div>
  <div id="invoices" style="margin-top:6px">Loading...</div>
 </div>
</section>

<script>
const $ = (id) => document.getElementById(id);
let state = {wallets: []};
let currentTab = 'wallet';
let refreshingInvoices = false;
let refreshingState = false;

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => (
    {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
}
function fmt(n) {
  return (n == null) ? '-' : Number(n).toLocaleString();
}
function showMsg(id, text, cls) {
  const el = $(id);
  el.className = 'msg ' + cls;
  el.textContent = text;
}
function showGlobalMsg(text, cls) { showMsg('global-msg', text, cls); }
function hideMsg(id) { $(id).className = 'msg'; }

async function api(path, opts) {
  let res;
  try {
    res = await fetch(path, opts);
  } catch (e) {
    throw new Error('cannot reach web server: ' + e.message);
  }
  let data = {};
  try { data = await res.json(); } catch (e) {}
  if (!res.ok) throw new Error(data.error || ('HTTP ' + res.status));
  return data;
}

async function refreshState() {
  if (refreshingState) return;
  refreshingState = true;
  let d;
  try { d = await api('/api/state'); }
  catch (e) { $('node-status').textContent = e.message; refreshingState = false; return; }
  state = d;
  const info = d.info;
  if (d.online && info) {
    $('node-status').textContent = 'height ' + Number(info.height).toLocaleString() +
      ' \u00b7 ' + info.peers + ' peer' + (info.peers === 1 ? '' : 's') +
      ' \u00b7 ' + info.pending + ' pending';
    $('mine-btn').disabled = false;
  } else {
    $('node-status').textContent = 'node offline - start "coin serve" (' +
      (d.error || 'RPC unreachable') + ')';
    $('mine-btn').disabled = true;
  }
  const wallets = d.wallets || [];
  let total = 0, known = true;
  for (const w of wallets) {
    if (w.balance == null) known = false; else total += w.balance;
  }
  $('total-balance').textContent = known ? fmt(total) : '-';

  const box = $('wallets');
  if (!wallets.length) {
    box.innerHTML = '<div class="card muted">No wallets yet - create one above.</div>';
  } else {
    box.innerHTML = wallets.map((w) => `
      <div class="card wallet-card">
        <div>
          <div style="font-weight:600">${esc(w.name || 'wallet')}</div>
          <div class="mono small" style="margin-top:4px">${esc(w.address)}</div>
        </div>
        <div style="text-align:right">
          <div class="balance">${w.balance == null ? '-' : fmt(w.balance)} <span class="muted small">ODC</span></div>
          <button class="secondary small" data-copy="${esc(w.address)}" onclick="copyText(this.dataset.copy, this)">Copy</button>
        </div>
      </div>`).join('');
  }
  syncSelect($('send-from'), wallets);
  syncSelect($('recv-wallet'), wallets);
  renderReceive();
  $('pending-box').textContent = (d.online && info && info.pending > 0)
    ? info.pending + ' pending transaction' + (info.pending === 1 ? '' : 's') +
      ' - mine a block to confirm.'
    : '';
  $('merchant-note').textContent = d.merchant_address
    ? 'Invoices pay to merchant wallet ' + d.merchant_address : '';
  refreshingState = false;
}

function syncSelect(sel, wallets) {
  const prev = sel.value;
  sel.innerHTML = wallets.map((w) => {
    const a = w.address || '';
    const short = a.length > 24 ? a.slice(0, 12) + '...' + a.slice(-6) : a;
    const label = (w.name || 'wallet') + ' - ' + short +
      (w.balance != null ? ' (' + fmt(w.balance) + ' ODC)' : '');
    return `<option value="${esc(a)}">${esc(label)}</option>`;
  }).join('');
  if (wallets.some((w) => w.address === prev)) sel.value = prev;
}

function renderReceive() {
  const addr = $('recv-wallet').value || '';
  $('recv-address').textContent = addr || 'No wallet';
  $('recv-uri').textContent = addr ? 'odc:' + addr : '';
}

async function copyText(text, btn) {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    if (btn) {
      const old = btn.textContent;
      btn.textContent = 'Copied';
      setTimeout(() => { btn.textContent = old; }, 1200);
    }
  } catch (e) { alert('Copy failed: ' + e); }
}

async function createWallet() {
  const btn = $('new-wallet-btn');
  const name = $('new-wallet-name').value.trim();
  btn.disabled = true;
  hideMsg('wallet-msg');
  try {
    const w = await api('/api/wallet', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({name: name})});
    $('new-wallet-name').value = '';
    await refreshState();
    showMsg('wallet-msg', 'Created wallet "' + (w.name || 'wallet') +
      '": ' + w.address, 'ok');
  } catch (e) {
    showMsg('wallet-msg', e.message, 'err');
  }
  btn.disabled = false;
}

async function sendTx() {
  const sender = $('send-from').value;
  const recipient = $('send-to').value.trim();
  const amount = parseInt($('send-amount').value, 10);
  const fee = parseInt($('send-fee').value, 10);
  if (!sender) return showMsg('send-msg', 'No sender wallet selected', 'err');
  if (!recipient) return showMsg('send-msg', 'Enter a recipient address', 'err');
  if (!(amount > 0)) return showMsg('send-msg', 'Amount must be a positive integer', 'err');
  if (!(fee >= 0)) return showMsg('send-msg', 'Fee must be zero or more', 'err');
  const btn = $('send-btn');
  btn.disabled = true; btn.textContent = 'Sending...';
  try {
    const d = await api('/api/send', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({sender, recipient, amount, fee})});
    showMsg('send-msg', 'Sent ' + amount + ' ODC (fee ' + fee + '). txid: ' + d.txid +
      ' - pending, mine a block to confirm.', 'ok');
    await refreshState();
  } catch (e) { showMsg('send-msg', e.message, 'err'); }
  btn.disabled = false; btn.textContent = 'Send';
}

async function mineBlock() {
  const btn = $('mine-btn');
  btn.disabled = true; const old = btn.textContent; btn.textContent = 'Mining...';
  try {
    const b = await api('/api/mine', {
      method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'});
    if (b && b.mining) {
      showGlobalMsg(b.message || 'A block is already being mined. Try again in a moment.', 'err');
    } else {
      showGlobalMsg('Mined block ' + b.index + ' (' + String(b.hash).slice(0, 12) + '...)', 'ok');
      if (currentTab === 'merchant') loadInvoices();
    }
  } catch (e) { showGlobalMsg(e.message, 'err'); }
  btn.textContent = old;
  await refreshState();
}

async function createInvoice() {
  const amount = parseInt($('inv-amount').value, 10);
  const label = $('inv-label').value.trim();
  if (!(amount > 0)) return showMsg('invoice-msg', 'Amount must be a positive integer', 'err');
  const btn = $('inv-btn');
  btn.disabled = true; btn.textContent = 'Creating...';
  try {
    const d = await api('/invoices', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({amount, label: label || null})});
    const uri = d.uri || ('odc:' + d.address + '?amount=' + d.amount);
    $('new-invoice').innerHTML = `
      <div class="card" style="margin-top:12px;background:#f8fafc">
        <div class="row between">
          <strong>Invoice ${esc(d.id)}</strong><span class="badge pending">PENDING</span>
        </div>
        <div class="balance" style="font-size:1.3em;margin:8px 0">${fmt(d.amount)} ODC</div>
        <div class="muted small">Payment address</div>
        <div class="mono">${esc(d.address)}</div>
        <div class="muted small" style="margin-top:8px">Payment URI</div>
        <div class="mono small">${esc(uri)}</div>
        <div class="row" style="margin-top:10px">
          <button class="secondary small" data-copy="${esc(d.address)}" onclick="copyText(this.dataset.copy, this)">Copy address</button>
          <button class="secondary small" data-copy="${esc(uri)}" onclick="copyText(this.dataset.copy, this)">Copy URI</button>
        </div>
      </div>`;
    hideMsg('invoice-msg');
    $('inv-amount').value = 1; $('inv-label').value = '';
    loadInvoices();
  } catch (e) { showMsg('invoice-msg', e.message, 'err'); }
  btn.disabled = false; btn.textContent = 'Create invoice';
}

async function loadInvoices() {
  if (refreshingInvoices) return;
  refreshingInvoices = true;
  try {
    const d = await api('/invoices');
    const invs = (d.invoices || []).slice().sort(
      (a, b) => (b.invoice.created_at || 0) - (a.invoice.created_at || 0));
    if (!invs.length) {
      $('invoices').innerHTML = '<div class="muted" style="padding:8px 0">No invoices yet.</div>';
      return;
    }
    $('invoices').innerHTML = invs.map((x) => {
      const inv = x.invoice;
      const pay = x.payment;
      const det = pay ? (' \u00b7 ' + pay.confirmations + ' conf' +
        (pay.block_index != null ? ' \u00b7 block ' + pay.block_index : '')) : '';
      const uri = 'odc:' + inv.address + '?amount=' + inv.amount;
      return `<div class="invoice-row">
        <div class="row between">
          <div><strong>${fmt(inv.amount)} ODC</strong>${inv.label ? ' \u00b7 ' + esc(inv.label) : ''}
            <span class="muted small">#${esc(String(inv.id).slice(0, 8))}</span></div>
          <span class="badge ${esc(x.status)}">${esc(String(x.status).toUpperCase() + det)}</span>
        </div>
        <div class="mono small" style="margin-top:6px">${esc(inv.address)}</div>
        <div class="row" style="margin-top:6px">
          <button class="secondary small" data-copy="${esc(inv.address)}" onclick="copyText(this.dataset.copy, this)">Copy address</button>
          <button class="secondary small" data-copy="${esc(uri)}" onclick="copyText(this.dataset.copy, this)">Copy URI</button>
        </div>
      </div>`;
    }).join('');
  } catch (e) {
    $('invoices').innerHTML = '<div class="err-text">' + esc(e.message) + '</div>';
  } finally { refreshingInvoices = false; }
}

async function sweepPaid() {
  const btn = $('sweep-btn');
  btn.disabled = true; const old = btn.textContent; btn.textContent = 'Sweeping...';
  hideMsg('sweep-msg');
  try {
    const d = await api('/api/sweep', {
      method: 'POST', headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({fee: 1})});
    showMsg('sweep-msg', d.message || 'Done.', 'ok');
    loadInvoices();
  } catch (e) { showMsg('sweep-msg', e.message, 'err'); }
  btn.disabled = false; btn.textContent = old;
  await refreshState();
}

function showTab(name) {
  currentTab = name;
  for (const t of ['wallet', 'send', 'receive', 'merchant']) {
    $('tab-' + t).style.display = (t === name) ? '' : 'none';
    const btn = document.querySelector('.tabs button[data-tab="' + t + '"]');
    if (btn) btn.classList.toggle('active', t === name);
  }
  if (name === 'receive') renderReceive();
  if (name === 'merchant') loadInvoices();
  try { history.replaceState(null, '', '#' + name); } catch (e) {}
}

function poll() {
  refreshState().then(() => {
    if (currentTab === 'merchant') loadInvoices();
    setTimeout(poll, 3000);
  });
}

showTab((location.pathname.replace(/\/+$/, '').endsWith('/pos')) ? 'merchant'
  : (['wallet', 'send', 'receive', 'merchant'].includes(location.hash.slice(1))
     ? location.hash.slice(1) : 'wallet'));
refreshState();
setTimeout(poll, 3000);
</script>
</body></html>
"""


class ChainSnapshot:
    """Cached parsed blockchain.json, refreshed when the file changes.

    Replaying a 20k+ block chain takes several seconds, so the web server
    keeps the parsed chain and only reloads when mtime/size changes.
    """

    def __init__(self, path, initial_chain=None):
        self.path = Path(path) if path else None
        self.lock = threading.RLock()
        self._chain = initial_chain
        self._key = self._stat_key() if initial_chain is not None else None

    def _stat_key(self):
        if self.path is None:
            return None
        try:
            st = self.path.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    def get(self):
        """Return the chain, re-reading blockchain.json if it changed."""
        with self.lock:
            if self.path is None:
                return self._chain
            key = self._stat_key()
            if key is None:
                return self._chain
            if self._chain is not None and key == self._key:
                return self._chain
            try:
                fresh = Blockchain.from_dict(json.loads(self.path.read_text()))
            except (json.JSONDecodeError, OSError, ValueError):
                return self._chain
            self._chain = fresh
            self._key = key
            return fresh

    def adopt(self):
        """Mark the in-memory chain as matching the current file."""
        with self.lock:
            self._key = self._stat_key()

    def invalidate(self):
        with self.lock:
            self._key = None


class WebHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, snapshot, store, rpc_addr, min_confirmations=1,
                 merchant_address=None, initial_chain=None, wallet_list=None):
        super().__init__(addr, PaymentHTTPHandler)
        self.snapshot = snapshot
        self.store = store
        self.rpc_addr = rpc_addr
        self.min_confirmations = min_confirmations
        self.merchant_address = merchant_address
        self.initial_chain = initial_chain
        if wallet_list is None:
            wallet_list = []
            if initial_chain is not None:
                wallet_list = [{"name": w.name, "address": w.address}
                               for w in initial_chain.wallets.values()]
        self.wallet_list = wallet_list
        self.store_lock = threading.Lock()


class PaymentHTTPHandler(BaseHTTPRequestHandler):
    server_version = "OdicoinWeb/1.0"

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, body, ctype="application/json"):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode("utf-8")
        if ctype.startswith("text/") or ctype == "application/json":
            ctype += "; charset=utf-8"
        try:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json_body(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            raise ValueError("bad json")
        if not isinstance(data, dict):
            raise ValueError("JSON object required")
        return data

    def _rpc(self, method, params=None, timeout=15):
        host, port = self.server.rpc_addr
        return rpc_call(host, port, method, params or {}, timeout=timeout)

    # ---------- GET ----------

    def do_GET(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        try:
            if path in ("/", "/pos"):
                return self._send(200, WEB_HTML, "text/html")
            if path == "/api/state":
                return self._send(200, self._api_state())
            if path == "/invoices":
                srv = self.server
                with srv.snapshot.lock:
                    chain = srv.snapshot.get()
                    with srv.store_lock:
                        invs = list(srv.store.all())
                    data = [invoice_status(chain, inv, srv.min_confirmations)
                            for inv in invs]
                return self._send(200, {"invoices": data})
            if path.startswith("/invoices/"):
                inv_id = path[len("/invoices/"):]
                with self.server.store_lock:
                    inv = self.server.store.get(inv_id)
                if inv is None:
                    return self._send(404, {"error": "not found"})
                srv = self.server
                with srv.snapshot.lock:
                    st = invoice_status(srv.snapshot.get(), inv,
                                        srv.min_confirmations)
                return self._send(200, st)
            return self._send(404, {"error": "not found"})
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except OSError as e:
            return self._send(502, {"error": "node unreachable: %s" % e})
        except Exception as e:
            return self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})

    # ---------- POST ----------

    def do_POST(self):
        path = urlparse(self.path).path.rstrip("/") or "/"
        try:
            data = self._json_body()
            if path == "/invoices":
                return self._send(201, self._create_invoice(data))
            if path == "/api/send":
                return self._send(200, self._api_send(data))
            if path == "/api/wallet":
                return self._send(201, self._api_create_wallet(data))
            if path == "/api/mine":
                return self._send(200, self._api_mine())
            if path == "/api/sweep":
                return self._send(200, self._api_sweep(data))
            return self._send(404, {"error": "not found"})
        except ValueError as e:
            return self._send(400, {"error": str(e)})
        except OSError as e:
            return self._send(502, {"error": "node unreachable: %s" % e})
        except Exception as e:
            return self._send(500, {"error": "%s: %s" % (type(e).__name__, e)})

    # ---------- API handlers ----------

    def _api_state(self):
        srv = self.server
        info = None
        error = None
        online = False
        wallets_out = []
        # Prefer one round trip (getstate) so the dashboard stays responsive
        # even when many users refresh at once.
        try:
            state = self._rpc("getstate", timeout=8)
            if isinstance(state, dict) and isinstance(state.get("info"), dict):
                info = state["info"]
                online = True
                rows = state.get("wallets") or []
                srv.wallet_list = [
                    {"name": r.get("name"), "address": r["address"]}
                    for r in rows if isinstance(r, dict) and r.get("address")]
                for r in rows:
                    if not isinstance(r, dict) or not r.get("address"):
                        continue
                    wallets_out.append({
                        "name": r.get("name"),
                        "address": r["address"],
                        "balance": r.get("balance"),
                    })
        except Exception:
            # Fallback for older nodes without getstate.
            try:
                info = self._rpc("getinfo", timeout=5)
                online = True
            except Exception as e:
                error = str(e) or type(e).__name__
            if online:
                try:
                    rows = self._rpc("listwallets", timeout=5)
                    if isinstance(rows, list):
                        srv.wallet_list = [
                            {"name": r.get("name"), "address": r["address"]}
                            for r in rows if r.get("address")]
                except Exception:
                    pass
            for w in srv.wallet_list:
                bal = None
                if online:
                    try:
                        bal = self._rpc("getbalance", {"address": w["address"]},
                                        timeout=5)
                    except Exception as e:
                        online = False
                        error = str(e) or type(e).__name__
                if bal is None and srv.initial_chain is not None:
                    try:
                        bal = srv.initial_chain.get_balance(w["address"])
                    except Exception:
                        bal = None
                wallets_out.append({"name": w.get("name"), "address": w["address"],
                                    "balance": bal})
        return {"online": online, "info": info, "error": error,
                "wallets": wallets_out, "merchant_address": srv.merchant_address,
                "min_confirmations": srv.min_confirmations}

    def _api_create_wallet(self, data):
        name = str(data.get("name") or "").strip()
        result = self._rpc("createwallet", {"name": name}, timeout=15)
        try:
            rows = self._rpc("listwallets", timeout=5)
            if isinstance(rows, list):
                self.server.wallet_list = [
                    {"name": r.get("name"), "address": r["address"]}
                    for r in rows if r.get("address")]
        except Exception:
            pass
        return result

    def _api_send(self, data):
        srv = self.server
        sender = str(data.get("sender") or "")
        recipient = str(data.get("recipient") or "").strip()
        try:
            amount = int(data.get("amount"))
            fee = int(data.get("fee", 0))
        except (TypeError, ValueError):
            raise ValueError("amount and fee must be integers")
        if not sender:
            raise ValueError("sender is required")
        if not recipient:
            raise ValueError("recipient is required")
        if not recipient.startswith("odc_"):
            raise ValueError("recipient must be an odc_ address")
        if amount <= 0:
            raise ValueError("amount must be positive")
        if fee < 0:
            raise ValueError("fee must be non-negative")
        with srv.snapshot.lock:
            chain = srv.snapshot.get()
            tx = chain.create_transaction(sender, recipient, amount, fee=fee)
            try:
                tid = self._rpc("submitrawtx", {"tx": tx.to_dict()}, timeout=30)
            except (ValueError, OSError):
                # Our snapshot is out of sync with the node; reload next time.
                srv.snapshot.invalidate()
                raise
            # If the node's tip still matches our snapshot, our local chain
            # (with tx now in pending) is current; adopt the new file mtime.
            try:
                info = self._rpc("getinfo", timeout=5)
            except Exception:
                info = None
            if (info and info.get("best_hash") == chain.chain[-1].hash
                    and info.get("height") == len(chain.chain)):
                srv.snapshot.adopt()
            else:
                srv.snapshot.invalidate()
        return {"txid": tid, "sender": sender, "recipient": recipient,
                "amount": amount, "fee": fee}

    def _api_mine(self):
        try:
            block = self._rpc("mine", timeout=300)
        except ValueError as e:
            if "already being mined" in str(e).lower():
                return {"mining": True, "message": str(e)}
            raise
        self.server.snapshot.invalidate()
        return {"index": block["index"], "hash": block["hash"],
                "nonce": block.get("nonce")}

    def _api_sweep(self, data):
        srv = self.server
        try:
            fee = int(data.get("fee", 1))
        except (TypeError, ValueError):
            raise ValueError("fee must be an integer")
        if fee < 0:
            raise ValueError("fee must be non-negative")
        if not srv.merchant_address:
            raise ValueError("no merchant wallet configured")
        with srv.snapshot.lock:
            chain = srv.snapshot.get()
            merchant = chain.get_wallet(address=srv.merchant_address)
            with srv.store_lock:
                invs = list(srv.store.all())
            txs = []
            merchant_secret = merchant.secret_hex()
            for inv in invs:
                if inv.index is None:
                    continue  # legacy invoice, no HD child secret
                if invoice_status(chain, inv, 1).get("status") != "paid":
                    continue
                try:
                    child_secret = derive_child_private(merchant_secret, inv.index)
                except ValueError:
                    continue
                child_kp = KeyPair.from_secret(child_secret)
                if child_kp.address() != inv.address:
                    continue
                balance = chain.get_balance(inv.address)
                if balance <= fee:
                    continue
                temp_wallet = Wallet(child_kp, name="_sweep_" + inv.id[:8])
                chain.wallets[inv.address] = temp_wallet
                try:
                    tx = chain.create_transaction(inv.address, merchant.address,
                                                  balance - fee, fee=fee)
                except ValueError as e:
                    srv.snapshot.invalidate()
                    raise ValueError("sweep failed for invoice %s: %s"
                                     % (inv.id[:8], e))
                finally:
                    chain.wallets.pop(inv.address, None)
                txs.append((inv, tx, balance - fee))
            if not txs:
                return {"swept": [], "mined": None, "message": "Nothing to sweep."}
            swept = []
            try:
                for inv, tx, amount in txs:
                    tid = self._rpc("submitrawtx", {"tx": tx.to_dict()}, timeout=30)
                    swept.append({"invoice_id": inv.id, "txid": tid,
                                  "amount": amount})
                block = self._rpc("mine", timeout=300)
            except (ValueError, OSError):
                srv.snapshot.invalidate()
                raise
            srv.snapshot.invalidate()
        total = sum(s["amount"] for s in swept)
        return {
            "swept": swept,
            "mined": {"index": block["index"], "hash": block["hash"]},
            "message": "Swept %d ODC from %d invoice(s) to merchant and mined "
                       "block %d." % (total, len(swept), block["index"]),
        }

    def _create_invoice(self, data):
        amount = data.get("amount", 0)
        if amount is None:
            raise ValueError("amount is required")
        try:
            amount = int(amount)
        except (TypeError, ValueError):
            raise ValueError("amount must be an integer")
        if amount <= 0:
            raise ValueError("amount must be positive")
        with self.server.store_lock:
            inv = self.server.store.create(
                amount=amount, label=data.get("label"), memo=data.get("memo"),
                expires_at=data.get("expires_at"))
        return {
            **inv.to_dict(),
            "uri": build_uri(inv.address, amount=inv.amount, label=inv.label,
                             memo=inv.memo, expires_at=inv.expires_at),
            "status": "pending",
        }


def run_payment_server(chain, store, port=8080, min_confirmations=1,
                       chain_file=None, rpc_host="127.0.0.1", rpc_port=8433,
                       merchant_address=None, bind_host="0.0.0.0"):
    snapshot = ChainSnapshot(chain_file, initial_chain=chain)
    wallet_list = [{"name": w.name, "address": w.address}
                   for w in chain.wallets.values()]
    server = WebHTTPServer(
        (bind_host, port), snapshot, store,
        rpc_addr=(rpc_host, rpc_port),
        min_confirmations=min_confirmations,
        merchant_address=merchant_address or store.merchant_address,
        initial_chain=chain, wallet_list=wallet_list)
    print(f"Odicoin web UI on http://{bind_host}:{port}  "
          f"(node RPC {rpc_host}:{rpc_port}, ctrl-c to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
    finally:
        server.server_close()
