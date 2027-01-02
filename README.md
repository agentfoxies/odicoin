# Odicoin (ODC)

Odicoin is an independently developed, Python-based peer-to-peer cryptocurrency with proof-of-work mining, local digital wallets, and Tor-capable node networking. This repository contains the reference node, CLI, local web dashboard, and native PyQt6 desktop application.

> **Status:** Odicoin is a completed v1.0.0 release. It is a working proof-of-work blockchain with wallets, mining, P2P networking, encrypted transport, Tor support, and a native desktop application. It has not been independently audited. It has no exchange listing and no market price. It should not be treated as an investment or used to hold real money until an independent security audit is performed.

## Overview

Odicoin implements a Bitcoin-shaped UTXO blockchain in plain Python. Nodes validate blocks and transactions, synchronize over TCP, and can connect to `.onion` peers through Tor SOCKS5. Wallet keys are stored locally in the node's data file (`blockchain.json`) and can be encrypted at rest with a password.

The project is intended as a runnable, inspectable cryptocurrency software project: you can run a node, create a wallet, mine blocks, send/receive ODC, and operate a public seed node.

## Implemented Features

The following features are implemented in the current source code:

- **Proof-of-work blockchain:** SHA-256 block hashing, adjustable difficulty, coinbase rewards, halving schedule, merkle roots, and longest-valid-chain selection.
- **UTXO transaction model:** Signed transactions, transaction validation, mempool with expiry/size checks, and fee support.
- **Wallets and addresses:** secp256k1 keypairs, `odc_` base58check-style addresses, wallet creation/listing, balance lookup, and local transaction history.
- **Wallet encryption (at rest):** `coin wallet encrypt/decrypt/change-password` using PBKDF2-HMAC-SHA256 and AES-256-GCM (`cryptography`).
- **Separated wallet storage:** Wallet keys are stored in `wallets.json` (separate from `blockchain.json` chain data), with restrictive file permissions where supported.
- **P2P networking:** TCP JSON protocol, peer discovery via PEX (`peers.json`), seed reconnect behavior, header/block sync, and fork/reorg handling.
- **Tor support:** Outbound `.onion` connections via Tor SOCKS5 proxy (`--tor-proxy`, default `127.0.0.1:9050`) and seed hidden-service operation.
- **Local RPC and web dashboard:** Node RPC on localhost and a browser dashboard (`coin web`) for wallet, send, receive, mining, and basic merchant/payment tools.
- **Native desktop GUI (PyQt6):** Overview, Send, Receive, Transactions, and Mining tabs; wallet creation; QR code receive URI; local node status; and Seed mode onion display/copy.
- **Desktop packaging:** PyInstaller build scripts/spec for macOS/Windows and GitHub Actions workflows for Windows/Linux builds and release artifacts.
- **CLI tools:** Commands for node serving, mining, wallet management, balance/info queries, payments, and history.

## Technology Stack

- **Language:** Python 3
- **GUI:** PyQt6
- **Cryptography:** `ecdsa` (secp256k1 signatures), `cryptography` (wallet encryption, P2P transport crypto)
- **Networking:** Python sockets/asyncio, Tor SOCKS5 for `.onion` peers
- **Packaging:** PyInstaller, Inno Setup (Windows installer), DMG packaging (macOS)
- **CI:** GitHub Actions

## Repository Structure

```text
coin/                 Core node, CLI, RPC, P2P, wallet, and GUI code
coin/gui/             Native PyQt6 desktop application
build/                Desktop build scripts/specs (PyInstaller/Inno Setup)
packaging/            Legacy thin launcher scripts
docs/screenshots/     README screenshots
.github/workflows/    CI/release workflows
SEEDS.md              Bootstrap seed node list
RUN-A-NODE.md         Node/seed operator guide
RELEASES.md           Desktop release/install notes
WHITEPAPER.md         Design notes
```

## Installation

### Option 1: Desktop installer (Windows/macOS)

Prebuilt desktop installers are published on the [GitHub Releases](https://github.com/agentfoxies/odicoin/releases) page when a release is available.

Available artifacts (when published):

- `Odicoin-Wallet-macOS-<ver>.dmg`
- `Odicoin-Seed-macOS-<ver>.dmg`
- `Odicoin-Wallet-Setup-<ver>.exe`
- `Odicoin-Seed-Setup-<ver>.exe`
- `SHA256SUMS.txt`

Current v1.0.0 SHA256 checksums:

```text
059b11fd6d3af9175d2e8868cbbba8ea9bef4b3919e5a1c4b1514b15339a3682  Odicoin-Wallet-macOS-v1.0.0.dmg
1be3d8cf69efcb885f6afbcb0cc4f1ebb4fe800a91884ace50420d4a125a16af  Odicoin-Seed-macOS-v1.0.0.dmg
e9648ef8560bd2147cc5e9beab14cb893701f008a298f8506a73a18c6b9a9bb2  Odicoin-Wallet-Setup-v1.0.0.exe
8c524b2e74d463e4c6216f12cbd7e8025353f0969a6958a000588819d04cd928  Odicoin-Seed-Setup-v1.0.0.exe
```

#### Windows

1. Download the appropriate `Setup.exe` from Releases.
2. Run the installer (per-user installer; no admin required by the installer configuration).
3. Launch Odicoin from the Start Menu or desktop shortcut.
4. On first run, complete the setup wizard and choose a data directory/wallet options.

#### macOS

1. Download the appropriate `.dmg` from Releases.
2. Open the DMG and drag Odicoin to Applications.
3. If macOS Gatekeeper blocks an unsigned build, right-click the app and choose **Open**.
4. On first run, complete the setup wizard.

See [RELEASES.md](RELEASES.md) for release/install notes.

### Option 2: Run from source (Linux/macOS/Windows)

Requirements:

- Python 3.10+ recommended
- `pip`
- Tor (required for `.onion` seed peers; the desktop build can bundle Tor)

```bash
git clone https://github.com/agentfoxies/odicoin.git
cd odicoin
python3 -m pip install -e '.[gui]'
```

For a minimal CLI/node setup without GUI dependencies:

```bash
python3 -m pip install ecdsa cryptography
```

## Running Odicoin

### Run a node (CLI)

Start a node and connect to bootstrap seeds from `SEEDS.md`:

```bash
python3 -m coin serve --port 8333 --rpc-port 8433 \
  --peer $(grep -Eo '[a-z2-7]{56}\.onion:[0-9]+' SEEDS.md | paste -sd, -)
```

Notes:

- `.onion` peers use Tor SOCKS5 on `127.0.0.1:9050` by default (`--tor-proxy` to override).
- The node listens for P2P on `--port` and local RPC on `127.0.0.1:--rpc-port`.
- The running node is the single writer of chain/wallet data files (`blockchain.json` + `wallets.json`).

### Create a wallet

```bash
python3 -m coin wallet new --name miner
python3 -m coin wallet list
```

To encrypt wallet secrets at rest:

```bash
python3 -m coin wallet encrypt
```

If the node is running with encrypted wallets, provide the password via:

```bash
export ODC_WALLET_PASSWORD='your-password'
# or
python3 -m coin serve ... --wallet-password-file /path/to/password.txt
```

### Mine blocks

Mine through the running node RPC (recommended when a node is already running):

```bash
python3 -m coin mine --rpc 127.0.0.1:8433
```

### Check balance / send ODC

```bash
python3 -m coin balance <odc_address>
python3 -m coin send <from_odc_address> <to_odc_address> <amount> --fee 1
```

### Run the web dashboard

In a separate terminal:

```bash
python3 -m coin web --port 8080
```

Open `http://127.0.0.1:8080`.

The web dashboard provides local wallet creation, balance view, send/receive, mining, and basic merchant/payment tools.

### Run the native desktop GUI

```bash
python3 -m coin gui
```

Desktop mode can also be launched with `--seed-mode` and managed node options. The packaged desktop builds use a managed launcher that prepares the data directory and starts the local node/Tor as needed.

## Screenshots

Screenshots below show the native PyQt6 desktop interface rendered with local test data.

### Wallet overview

![Odicoin desktop wallet overview](docs/screenshots/wallet-overview.png)

### Send transaction

![Odicoin send transaction screen](docs/screenshots/send-transaction.png)

### Receive address / QR

![Odicoin receive address screen](docs/screenshots/receive-address.png)

### Transactions

![Odicoin transactions screen](docs/screenshots/transactions.png)

### Mining

![Odicoin mining screen](docs/screenshots/mining.png)

## Architecture / Technical Overview

### Chain and consensus

- Blocks contain a header (index, previous hash, timestamp, nonce, difficulty bits, merkle root) and transactions.
- Proof of work uses SHA-256 block hashes under a difficulty target.
- The node validates blocks/transactions, tracks UTXOs, and selects the longest valid chain (with reorg handling).

### Transactions and wallets

- Wallets are secp256k1 keypairs.
- Addresses are `odc_`-prefixed encoded public-key hashes.
- Transactions spend UTXOs and are signed by the sender wallet.
- Wallet secrets can be stored encrypted in `blockchain.json` (`enc:` prefix).

### Networking

- Nodes communicate over a TCP JSON message protocol.
- Bootstrap peers are listed in `SEEDS.md`; nodes also learn peers through PEX.
- `.onion` peers are dialed through Tor SOCKS5.
- P2P transport supports opportunistic encryption (X25519/HKDF/ChaCha20-Poly1305; `--p2p-encryption auto|on|off`).

### Data and runtime model

- Chain state file: `blockchain.json` (chain/UTXO/mempool state; no wallet private keys).
- Wallet file: `wallets.json` (local wallet keys; can be encrypted at rest). Legacy `blockchain.json` files that still contain wallets are auto-migrated on load/save.
- Desktop data directory defaults to an OS-appropriate app data location (see [RELEASES.md](RELEASES.md)).
- RPC/web interfaces are intended for local use.

## Running a Seed Node

Running a stable seed node helps new nodes bootstrap.

1. Run a reachable Odicoin node.
2. Configure a Tor hidden service (example in `torrc.example`).
3. Start Odicoin with `--tor /path/to/hidden_service_dir` and your peer list.
4. Share your `.onion:8333` address. For public bootstrap inclusion, open a PR adding it to [SEEDS.md](SEEDS.md).

You do not need to add every community node to `SEEDS.md`. A small number of stable bootstrap seeds is enough; nodes can discover additional peers through PEX.

See [RUN-A-NODE.md](RUN-A-NODE.md) for operator details.

## Development status

Odicoin v1.0.0 is a completed implementation of a proof-of-work
cryptocurrency. The chain, wallet, P2P layer, mining, and desktop
application are functional and tested.

It has not been independently security-audited. It has no exchange
listing and no market price. It is not suitable for storing value.

If you are evaluating Odicoin as an investment: don't. If you are
evaluating it as a software project: the code is the specification.
If you find a bug, the issue tracker is open.

## Security Disclaimer

- **Back up both `wallets.json` and `blockchain.json` (and your full data directory).** `wallets.json` contains private keys.
- **Never share private keys, `wallets.json`, or unencrypted backups.**
- **Encrypt wallets at rest** (`coin wallet encrypt`) and protect the password.
- **Do not expose local RPC/web ports to the public internet.**
- **Odicoin has not been independently audited. Use it at your own risk.**

## Contributing

Contributions and bug reports are welcome.

- Read [CONTRIBUTING.md](CONTRIBUTING.md).
- Use [SEEDS.md](SEEDS.md) and [RUN-A-NODE.md](RUN-A-NODE.md) for seed/operator changes.
- For bugs, include reproduction steps, logs, OS/Python version, and relevant command/config details.
- Do not include private keys, wallet files, or secrets in issues or pull requests.

## Documentation

- [RELEASES.md](RELEASES.md) — Desktop release/install notes
- [RUN-A-NODE.md](RUN-A-NODE.md) — Run a node / seed operator guide
- [SEEDS.md](SEEDS.md) — Bootstrap seed list
- [WHITEPAPER.md](WHITEPAPER.md) — Design notes
- [TRADES.md](TRADES.md) — Trade log
- [CONTRIBUTING.md](CONTRIBUTING.md) — Contribution guidelines

## License

This project is licensed under the MIT License. See [LICENSE](LICENSE).
