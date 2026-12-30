# Odicoin — a tiny proof-of-work cryptocurrency (Bitcoin-style)

A minimal cryptocurrency engine modeled on Bitcoin. It uses only the Python
standard library plus the [`ecdsa`](https://pypi.org/project/ecdsa/) package
for keys and signatures.

**Real-world trades:** see [TRADES.md](TRADES.md).

It implements:

- **Target-based proof of work**: a block hash is valid if `int(hash, 16) < target`
- **ECDSA keypairs**: wallet addresses are `odc_...` addresses derived from the
  public key (hash160 + base58); secrets are ECDSA private key hex
- **Signed transactions**: each input carries `(txid, vout, pubkey, sig)`,
  signed with the sighash of the transaction
- **UTXO accounting**: balances are computed from unspent transaction outputs
- **Transaction fees**: the difference between inputs and outputs goes to the
  miners (via the block's coinbase)
- **Coinbase**: every block ends with a coinbase paying the block reward +
  collected fees to the miner
- **Merkle root** in the block header (header-only validation possible)
- **Full validation on load**: the chain is replayed and every block checked
  (PoW, previous-hash links, merkle root, signatures, UTXO coverage, coinbase values)
- **Difficulty adjustment**: every `adjust_interval` blocks, the target is
  rescaled so blocks target ~`block_time` seconds
- **Halving**: block reward halves every `halving_interval` blocks
- **P2P networking**: asyncio TCP, newline-delimited JSON, header-first sync,
  longest-valid-chain fork choice, reorg support, seed-peer auto-reconnect,
  peer exchange (PEX)
- **Payment protocol**: `odc:` URIs, merchant invoices, and a minimal POS server

## Files

- `config.json` — coin parameters
- `WHITEPAPER.md` — the design document
- `coin/crypto.py` — ECDSA keys, addresses, sign/verify helpers
- `coin/core.py` — blockchain engine (wallets, UTXOs, signed transactions,
  PoW mining, validation, merkle root, persistence)
- `coin/p2p.py` — P2P node (asyncio, newline-JSON protocol, header-first sync)
- `coin/rpc.py` — small JSON RPC for the CLI to talk to a running node
- `coin/payments.py` — `odc:` URI parsing and invoice tracking
- `coin/payment_server.py` — local web dashboard (wallet, send, receive, merchant POS) + HTTP API
- `coin/tor.py` — Tor helpers: read the onion hostname, SOCKS5 client for `.onion` peers
- `coin/cli.py` — command line interface
- `torrc.example` — template torrc for hosting a hidden service
- `packaging/` — one-click launcher sources and build scripts (`macos/`,
  `windows/`, `build_all.sh`) producing `dist/Odicoin.dmg` and
  `dist/Odicoin-Windows.zip`
- `blockchain.json` — generated chain file (created automatically, gitignored)

## Running a node

```bash
git clone https://github.com/agentfoxies/odicoin.git
cd odicoin && python3 -m pip install ecdsa
python3 -m coin serve --port 8333 --rpc-port 8433 --peer $(grep -Eo '[a-z2-7]{56}\.onion:[0-9]+' SEEDS.md | paste -sd, -)
```

That's the only dependency. The command above connects to every seed listed in
[SEEDS.md](SEEDS.md). Full step-by-step (Tor setup, dashboard, running a public
seed): [RUN-A-NODE.md](RUN-A-NODE.md).

You can mine, send, and use the payment protocol from inside the `odicoin/`
folder. No installation step is needed — `python3 -m coin` finds the package
in the current directory.


## P2P nodes

Nodes connect over TCP. To reach peers that don't have a public IP,
use **Tor hidden services** — the default and recommended way.

### Install Tor

| OS | Command |
|---|---|
| macOS | `brew install tor && brew services start tor` |
| Linux | `sudo apt install tor && sudo systemctl start tor` |
| Windows | [Tor Expert Bundle](https://www.torproject.org/download/tor/) — extract, run `tor.exe` |

You need the **Tor daemon** (background service), not the Tor Browser.
The daemon listens on SOCKS5 port `9050` — that's what Odicoin's
`--tor-proxy` connects to.

### Host a node (publish a .onion address)

Add these lines to your torrc — see `torrc.example` for paths per OS:

    HiddenServiceDir /opt/homebrew/var/tor/odicoin/   # macOS
    HiddenServiceDir /var/lib/tor/odicoin/            # Linux
    HiddenServicePort 8333 127.0.0.1:8333

Create the directory, `chmod 700` it, and restart Tor. Tor writes your
address to `hostname` inside that directory.

Start the node and pass `--tor` so it prints the address:

    python3 -m coin serve --port 8333 --rpc-port 8433 \
        --tor /opt/homebrew/var/tor/odicoin

Output:

    Onion address: <random>.onion:8333

Share that address (put it in SEEDS.md).

### Connect to seeds

    python3 -m coin serve --port 8334 --rpc-port 8434 \
        --peer seed1.onion:8333,seed2.onion:8333

`--peer` accepts a comma-separated list and can be repeated. Use the full
seed list from [SEEDS.md](SEEDS.md) so your node is not tied to one machine.

When `--peer` is a `.onion` address and `--tor-proxy` is not given,
Odicoin **auto-uses** `127.0.0.1:9050` (Tor's default port). No extra
flag needed if Tor is running on the default port.

Seed peers are retried automatically every 15 seconds: if a seed is down
when this node starts, or restarts / drops the connection later, the node
keeps dialing it in the background and reconnects on its own. There is no
need to restart a node just because it shows `0 peers`.

Nodes also exchange peer addresses (PEX): once connected to any node, they
learn other known nodes and persist them in `peers.json` next to
`blockchain.json`. This means the network can grow past the hardcoded seed
list.

If your Tor SOCKS5 is on a different port, pass `--tor-proxy`:

    python3 -m coin serve --peer <seed>.onion:8333 --tor-proxy 127.0.0.1:9150

### Two nodes on one machine (test)

    # terminal 1 — host
    python3 -m coin serve --port 8333 --rpc-port 8433 --tor /opt/homebrew/var/tor/odicoin

    # terminal 2 — peer
    python3 -m coin serve --port 8334 --rpc-port 8434 \
        --peer <your-onion>.onion:8333

    # terminal 3 — mine, then verify sync
    python3 -m coin mine --rpc 127.0.0.1:8433
    python3 -c "import json; d=json.load(open('blockchain.json')); print('height:', len(d['chain']))"

### Syncing a node that is stuck on its own fork

If a node mined while disconnected, it has its own shorter chain. Once it
connects to a node with a longer chain, `serve` follows that chain's headers
from the common ancestor and reorgs automatically. In the logs you will see
`-> sidechain` for the incoming fork blocks, then `-> reorg`, then `-> tip` as
the rest of the chain is applied.

Consensus parameters (including `block_max_bytes`) are stored inside
`blockchain.json` when a chain is created; `config.json` only seeds new
chains. Changing `config.json` does not change an existing chain file. If a
node's chain file was created with different parameters than the network,
stop the node, back up `blockchain.json`, and update its `"config"` object to
match the network before syncing.

## One-click launchers (macOS `.dmg` / Windows `.exe`)

The launchers start everything in the background and open the dashboard,
so you don't have to keep typing the `serve` / `web` commands.

- **macOS:** open `Odicoin.dmg`, drag **Odicoin** (and **Stop Odicoin**) to
  Applications, then double-click **Odicoin**. It makes sure Tor is running
  (starts the Homebrew service if not), starts the node on 8333/8433 with the
  onion hidden service, starts the dashboard on 8080, and opens
  `http://127.0.0.1:8080/` in the browser. Already-running pieces are left
  alone, so clicking it again just opens the page. **Stop Odicoin** stops the
  node and dashboard (Tor keeps running). Logs go to `.run/node.log` and
  `.run/web.log` in the repo. It looks for the repo at `~/crypto-coin`
  (override with `ODICOIN_HOME`).
- **Windows:** unzip `Odicoin-Windows.zip` into your odicoin folder (for
  example `C:\Users\hmawg\odicoin`) and double-click **Odicoin.exe**. It
  starts Tor if `tor.exe` can be found (next to the exe, in the repo, or in
  a folder with "tor" in its name under your Desktop; or set `ODICOIN_TOR`),
  starts one node on 8334/8434 with the Mac onion seed, starts the dashboard
  on 8080 (RPC 8434), and opens `http://127.0.0.1:8080/`. **Stop Odicoin.exe**
  stops the node and dashboard.
- Both need the repo and Python 3 with `ecdsa`; the Windows exe is a small
  launcher (not a bundled Python runtime). Build them yourself with
  `packaging/build_all.sh` (macOS needs Xcode command line tools; the Windows
  cross-compile needs `brew install mingw-w64`).

## Contributing / decentralizing

- [RUN-A-NODE.md](RUN-A-NODE.md) — run a node in 3 commands.
- [CONTRIBUTING.md](CONTRIBUTING.md) — how to help (run a node/seed, report bugs, PRs).
- [SEEDS.md](SEEDS.md) — the seed list (add yours via PR).
- [WHITEPAPER.md](WHITEPAPER.md) — design and supply schedule.
- [TRADES.md](TRADES.md) — public log of real-world ODC trades.

To publish a release: tag a version (e.g. `v1.0.0`), attach
`dist/Odicoin.dmg`, `dist/Odicoin-Windows.zip`, and a SHA-256 checksum file,
and include the seed list / run-a-node instructions in the release notes.

## Web dashboard (wallet + merchant POS)

Keep the node running and start the web dashboard in another terminal:

    python3 -m coin web --port 8080

(`python3 -m coin pos --port 8080` is an alias and starts the same server.)

Open **http://127.0.0.1:8080/** (or `http://<your-LAN-IP>:8080/` from a
phone on the same Wi-Fi). The page has four tabs:

- **Wallet** — total confirmed balance, each wallet's balance/address, and
  **Create a new wallet** (name optional) so a new user can make an account
  right in the browser — no terminal step needed. The node saves the new
  wallet into that user's own `blockchain.json` via RPC.
- **Send** — pick a wallet, enter recipient `odc_...` address, amount and fee.
  A transaction must fit in one block (`block_max_bytes`, 200000 on the
  seed/Windows chains, about 1,350 inputs). A wallet full of small coinbases
  (e.g. 50 ODC mining rewards) can therefore only send so much at once (~67,000
  ODC at 50 ODC per UTXO); larger sends are rejected with a clear message
  instead of freezing the node. Send a smaller amount, let it confirm, then
  send the rest (the change can be spent as one input).
- **Receive** — pick a wallet and copy its address / `odc:` URI.
- **Merchant** — create invoices (unique HD address per invoice, live
  PENDING / CONFIRMING / PAID status), view all invoices, and **Sweep paid to
  merchant** to move paid invoice balances into the merchant wallet.

The header shows node height, peers and pending transactions, with a
**Mine block** button to confirm pending sends/invoices.

The dashboard does not write `blockchain.json` itself: balances come from the
running node's RPC, and send/mine/sweep build transactions and submit them
through that RPC. The node remains the single writer of the chain, and
restarting the web page/server does not drop P2P peers. The node must be
running (`coin serve`) for balances/send/mine to work. If the node's RPC is
not on the default `127.0.0.1:8433` (for example Windows uses `8434`), pass
`--rpc 127.0.0.1:8434`.

Merchant options: `--merchant NAME` (default `merchant`),
`--merchant-address ADDR`, `--confirmations N` (default 1). Invoices and HD
derivation state live in `invoices.json` and `hd_state.json` next to
`blockchain.json` — back them up together with `blockchain.json`.

JSON API (used by the page): `GET /api/state`, `POST /api/send`
(`{sender, recipient, amount, fee}`), `POST /api/wallet` (`{name}`, name
optional), `POST /api/mine`, `POST /api/sweep` (`{fee}`), `GET /invoices`,
`POST /invoices` (`{amount, label, memo}`), `GET /invoices/<id>`.
Node RPC also has `listwallets` and `createwallet` (`{name}`).

### Inviting other people

Anyone can join by running their own node and opening their own dashboard. The
short version is in [RUN-A-NODE.md](RUN-A-NODE.md).

For a Windows friend:

1. Install Python 3 (`python -m pip install ecdsa`) and git.
2. Get the code and the Windows launchers:
   `git clone https://github.com/agentfoxies/odicoin.git %USERPROFILE%\odicoin`,
   then unzip `Odicoin-Windows.zip` into that folder.
3. Double-click `Odicoin.exe`, wait for the first sync over Tor (can take a
   few minutes for the full chain), then open `http://127.0.0.1:8080/`.
4. **Wallet tab → Create wallet** (give it a name) → copy the new address.
   That is their account. They can also mine by clicking **Mine block**
   (rewards go to their wallet named `miner`, which they can create too).
5. Someone who already has ODC sends coins to that address, mines a block,
   and the balance appears.

Each person's wallets and keys live only in their own `blockchain.json`.
**Never share `blockchain.json`** (or a backup of it) — it holds private keys
for every wallet on that machine. Share addresses / `odc:` URIs or the code
and launchers instead.

The network is healthiest when several independent seeds are online (see
[SEEDS.md](SEEDS.md)). Nodes auto-retry seeds and use PEX to discover other
peers, but adding more real seed operators is still the main decentralization
step.

## Quickstart

```bash
python3 -m coin wallet new --name alice
python3 -m coin wallet new --name bob
# copy the addresses from the output

python3 -m coin send <sender_address> <recipient_address> 250 --fee 10
python3 -m coin mine
python3 -m coin wallet list
