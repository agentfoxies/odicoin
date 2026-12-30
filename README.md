# Odicoin (ODC)

**A tiny, mineable, peer-to-peer cryptocurrency you can actually run.**

## Download

Desktop installers (Seed/Wallet, macOS/Windows) are published on [GitHub Releases](https://github.com/agentfoxies/odicoin/releases) when tagged. See [RELEASES.md](RELEASES.md) for install/first-run notes.

Prefer terminal/source? See [RUN-A-NODE.md](RUN-A-NODE.md).

Odicoin is a Bitcoin-shaped proof-of-work coin written in plain Python. It has its own chain, signed transactions, P2P sync over Tor, a local wallet/dashboard, and a real (but small) network. It is a working prototype — not a production financial system.

> **Status:** experimental / prototype. Do not use it for money you cannot afford to lose.

---

## Pick your path

### A) "What is this?" (crypto-curious)

Odicoin is a small cryptocurrency you run yourself:
- **Your own coins:** mine blocks and earn ODC rewards.
- **Real transactions:** send ODC to an `odc_...` address, signed with your wallet key.
- **Real P2P network:** nodes sync blocks/transactions over TCP (and Tor `.onion`).
- **Your own wallet:** keys live in your local `blockchain.json` (can be encrypted).

What makes it Bitcoin-shaped: proof of work, UTXOs, signatures (secp256k1), coinbase rewards, halving, difficulty adjustment, merkle roots, longest-valid-chain reorgs.

What it is *not*: not audited, not an exchange token, not anonymous, no smart contracts, no guaranteed value.

Read the design: [WHITEPAPER.md](WHITEPAPER.md).

### B) "I want to mine / get coins" (friend setup)

**Requirements:** Python 3 + Tor (for `.onion` seeds).

```bash
git clone https://github.com/agentfoxies/odicoin.git
cd odicoin
python3 -m pip install ecdsa cryptography
```

Start a node (connects to the seed list):

```bash
python3 -m coin serve --port 8333 --rpc-port 8433 \
  --peer $(grep -Eo '[a-z2-7]{56}\.onion:[0-9]+' SEEDS.md | paste -sd, -)
```

In another terminal, create a wallet and mine:

```bash
python3 -m coin wallet new --name miner
python3 -m coin mine --rpc 127.0.0.1:8433
python3 -m coin wallet list
```

Or use the web dashboard:

```bash
python3 -m coin web --port 8080
# open http://127.0.0.1:8080
```

Dashboard tabs: **Wallet** (create wallet / see balances), **Send**, **Receive** (copy your `odc_...` address), **Mine block**.

To receive coins from someone else, share your `odc_...` address (never your `blockchain.json`).

### C) "I want to help the network" (run a seed)

The network is healthiest when several independent seeds run in different places.

1. Run a node (above).
2. Keep it online (VPS/home server/Raspberry Pi).
3. Publish a Tor onion so others can reach you:
   ```bash
   # torrc
   HiddenServiceDir /var/lib/tor/odicoin/
   HiddenServicePort 8333 127.0.0.1:8333
   ```
   Restart Tor, then start Odicoin with:
   ```bash
   python3 -m coin serve --port 8333 --rpc-port 8433 \
     --peer $(grep -Eo '[a-z2-7]{56}\.onion:[0-9]+' SEEDS.md | paste -sd, -) \
     --tor /var/lib/tor/odicoin
   ```
4. Open a PR adding your `address.onion:8333` to [SEEDS.md](SEEDS.md).

Full guide: [RUN-A-NODE.md](RUN-A-NODE.md). Contributor guide: [CONTRIBUTING.md](CONTRIBUTING.md).

---

## How it works (quick)

- **Chain:** blocks contain signed transactions; each block references the previous hash and meets a PoW target.
- **Accounts/wallets:** a wallet is a secp256k1 keypair; address = `odc_` + base58check(hash160(pubkey)).
- **Balances:** computed from UTXOs (unspent transaction outputs).
- **Mining:** `coin mine` / dashboard Mine builds a block, finds a valid nonce, broadcasts it, earns the block reward + fees.
- **Sync:** nodes use header-first sync, longest-valid-chain fork choice, and reorg support.
- **P2P:** TCP JSON protocol; seed peers auto-retry every 15s; peer exchange (PEX) discovers more peers (`peers.json`).
- **Transport privacy:** P2P links use opportunistic encrypted transport (X25519 + HKDF + ChaCha20-Poly1305, BIP324-inspired). `--p2p-encryption auto|on|off` (default auto).
- **Mempool:** validated, fee-aware, size-limited, TTL-expiring; invalid/oversized txs are rejected.

---

## Wallet safety (important)

`blockchain.json` contains your **private keys**.

- **Back it up.** Losing it means losing your wallets.
- **Never share it.** Anyone with the keys can spend your coins.
- **Encrypt it (recommended):**
  ```bash
  python3 -m coin wallet encrypt
  # prompts for password twice; stores secrets as enc:...
  ```
  Decrypt when needed:
  ```bash
  python3 -m coin wallet decrypt
  ```
  For commands that need signing (send/sweep/serve/web) you can provide:
  ```bash
  --wallet-password-file /path/to/password.txt
  # or env: ODC_WALLET_PASSWORD=...
  ```
- Old plaintext `blockchain.json` files still work (backwards compatible).

---

## Web dashboard

```bash
python3 -m coin serve --port 8333 --rpc-port 8433 --peer <seeds>   # node
python3 -m coin web --port 8080                                    # dashboard
```

Open http://127.0.0.1:8080.

- **Wallet** — balances + **Create wallet** (no terminal needed).
- **Send** — send ODC to an `odc_...` address (fee supported).
- **Receive** — copy address / payment URI.
- **Merchant** — create/track invoices; sweep paid invoice funds.

The dashboard talks to the node over local RPC (`127.0.0.1:8433` by default). The node is the single writer of `blockchain.json`.

Large sends: a single transaction must fit in a block (`block_max_bytes`, default 200000 bytes ≈ ~1350 inputs). If a wallet has many small mining-reward UTXOs, send in chunks (mine/confirm between chunks).

---

## Useful commands

```bash
python3 -m coin info
python3 -m coin wallet new --name alice
python3 -m coin wallet list
python3 -m coin balance <odc_address>
python3 -m coin send <from_addr> <to_addr> <amount> --fee 1
python3 -m coin mine --rpc 127.0.0.1:8433
python3 -m coin serve --port 8333 --rpc-port 8433 --peer seed1.onion:8333,seed2.onion:8333
python3 -m coin web --port 8080
```

---

## Windows / Mac launchers

`packaging/` contains one-click launchers:
- macOS: `packaging/build_macos.sh` → `dist/Odicoin.dmg`
- Windows: `packaging/build_windows.sh` (cross-compile with mingw-w64) → `dist/Odicoin-Windows.zip`

The launchers start Tor (if available), the node, and the web dashboard. They still require the code + Python + Tor on the machine (they are thin wrappers, not bundled runtimes).

---

## Security notes / limits

- **Prototype, not audited.** Expect bugs.
- **Wallet encryption is at-rest protection** for `blockchain.json`; it is not a full hardware-wallet/security model.
- **P2P encryption is opportunistic transport encryption** (no peer identity verification, like BIP324's baseline goal).
- **RPC/web are local admin interfaces** — do not expose them to the public internet.
- **No Sybil/DoS hardening** beyond basic validation/limits.
- **Consensus changes can fork the network.**

See [CONTRIBUTING.md](CONTRIBUTING.md) for how to report issues.

---

## Docs

- [RUN-A-NODE.md](RUN-A-NODE.md) — run a node / run a seed
- [SEEDS.md](SEEDS.md) — seed peer list
- [WHITEPAPER.md](WHITEPAPER.md) — design
- [TRADES.md](TRADES.md) — real-world trade log
- [CONTRIBUTING.md](CONTRIBUTING.md) — contribute / report bugs

License: MIT
