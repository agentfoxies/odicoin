# Odicoin: A Peer-to-Peer Electronic Cash System

**Author:** Malek (agentfoxies)  
**Date:** 2027-01-02  
**Version:** 1.0

---

## 1. Abstract

Odicoin is a proof-of-work cryptocurrency implementation with a UTXO transaction model, peer-to-peer networking, local wallet management, and a native desktop application. The system allows participants to create addresses, transfer units (ODC), mine blocks, and synchronize a shared ledger without a central coordinator. The implementation includes ECDSA secp256k1 signatures, SHA-256 proof-of-work, Tor onion routing support, encrypted P2P transport, and a local RPC/web/desktop interface. This document describes the software design and current implementation status. It is a description of software. It is not an investment prospectus and does not constitute financial advice.

## 2. Introduction

Bitcoin introduced a peer-to-peer electronic cash design in which transactions are ordered by proof-of-work and validated by network participants without a trusted third party. The core problem addressed by that design is double spending in a distributed setting: participants need a shared rule for which transaction history is accepted.

Odicoin follows the same general design shape: a chain of proof-of-work blocks, signed transactions spending previous outputs, and nodes that accept the longest valid chain. It is an independent implementation written in Python and packaged as a runnable node/wallet/desktop application. Odicoin does not claim to improve on Bitcoin's economic security or maturity; it implements a small, inspectable version of the same basic protocol ideas.

## 3. Design Overview

### 3.1 Proof of work

Each block header contains fields including index, previous hash, timestamp, nonce, difficulty/target, and merkle root. A block is valid only if its SHA-256 hash is below the configured target (`hash < target`). Miners search nonce values until a valid hash is found.

Difficulty is represented by the target. The implementation includes difficulty adjustment logic so block production can be retargeted over time.

### 3.2 Signatures

Wallets use secp256k1 ECDSA keypairs (via the `ecdsa` Python package). A transaction input references a previous unspent output (`txid`, `vout`) and includes the spender's public key and signature. Nodes verify signatures against the transaction sighash before accepting a transaction.

### 3.3 UTXO accounting

Odicoin uses an unspent transaction output (UTXO) model. A transaction consumes existing UTXOs as inputs and creates new outputs (`address`, `value`). The sum of outputs plus fee must not exceed the sum of inputs. Wallet balances are computed from currently unspent outputs.

### 3.4 Merkle root

Each block stores a merkle root over transaction IDs. The merkle root is computed with pairwise SHA-256d hashing; if a layer has an odd number of elements, the last element is duplicated (Bitcoin-style merkle tree construction).

### 3.5 Coinbase, reward, and halving

Each block includes a coinbase transaction that pays the block reward plus transaction fees to the miner address. The reward schedule supports halving by interval (`halving_interval` configuration). The configured supply/reward parameters target an approximate maximum supply of ~21.37M ODC (per project configuration), subject to consensus rules implemented by nodes.

### 3.6 Difficulty adjustment

The node adjusts the proof-of-work target according to configured block-time and adjustment-interval parameters. This is intended to keep block production near the configured target interval as hash power changes.

### 3.7 Fork choice

Nodes select the longest valid chain. When a valid competing branch becomes longer, the node reorgs by replaying the candidate chain and replacing local chain state if validation succeeds.

## 4. Network Architecture

### 4.1 P2P protocol

Nodes communicate over TCP using JSON messages delimited by newlines (or encrypted frames when encryption is negotiated). Implemented message types include:

- `version` — height and best hash
- `inv` — inventory announcement (`block` or `tx`)
- `getdata` — request block/tx by hash
- `block` / `tx` — object payloads
- `getblocks` / `getheaders` / `headers` — synchronization
- `getaddr` / `addr` — peer exchange (PEX)

### 4.2 Synchronization

Nodes perform header-first style synchronization and request missing blocks/data from peers. During block application, invalid blocks are rejected. The node can recover from chain-file corruption by truncating to the last valid chain prefix when loading.

### 4.3 Peer discovery and bootstrap

Bootstrap seeds are listed in `SEEDS.md` and can be passed as `--peer` values. Nodes also learn peers through PEX and persist known peers locally (`peers.json`). The node includes reconnect logic for seed peers and opportunistic connections to discovered peers (bounded by `MAX_PEERS`).

### 4.4 Encrypted P2P transport

P2P transport supports opportunistic encryption (BIP324-inspired): X25519 key exchange, HKDF-derived keys, and ChaCha20-Poly1305 encrypted frames. The mode is configurable (`--p2p-encryption auto|on|off`, default `auto`). In `auto` mode, nodes can interoperate with plaintext peers when required.

This transport encryption protects bytes on the wire. It does not provide peer identity authentication.

### 4.5 Tor support

Odicoin supports connecting to `.onion` peers through a Tor SOCKS5 proxy (`--tor-proxy`, default `127.0.0.1:9050`). A node can also publish a Tor hidden service for inbound P2P connections (Seed mode / `--tor` hidden-service directory).

### 4.6 Reorg handling

When a node receives a block that connects to a known side branch and the resulting valid branch is longer than the current chain, the node replays and adopts the longer valid chain. Transactions from orphaned blocks may return to mempool handling according to normal validation rules.

## 5. Wallets and Transactions

### 5.1 Address derivation

Addresses are derived from secp256k1 public keys and encoded with a base58check-style encoding using the `odc_` prefix. Transactions are sent to Odicoin addresses.

### 5.2 Wallet storage

Wallet private keys are stored in `wallets.json`, separate from `blockchain.json` chain state. Legacy files that contain wallets inside `blockchain.json` are auto-migrated on load/save. The software sets restrictive file permissions where supported.

### 5.3 Wallet encryption

Wallet secrets can be encrypted at rest using PBKDF2-HMAC-SHA256 and AES-256-GCM (via `cryptography`). Encrypted secrets are stored with an `enc:` prefix. The node/CLI can load encrypted wallets when a password is provided (`--wallet-password-file` or environment variable).

### 5.4 Backup model

Users must back up `wallets.json` and `blockchain.json`. A mnemonic seed phrase / BIP39 backup flow is not implemented. Losing wallet keys means losing the ability to spend associated funds.

## 6. Payment Protocol

### 6.1 URI format

Odicoin supports `odc:` payment URIs. The desktop GUI can generate a QR code and URI for a receiving address and optional amount.

### 6.2 Local APIs

The node exposes a local JSON RPC interface for operations such as status, balance, wallet creation, transaction submission, and mining. A local web dashboard and payment/merchant endpoints are also provided for local use.

### 6.3 Payment confirmation

Invoices/payments can be tracked by local services against chain state and confirmation depth. The implementation is intended for local/self-hosted use.

## 7. Current Implementation

### 7.1 Software components

- Python 3 implementation (`coin/` package)
- CLI (`python -m coin ...`)
- P2P node and JSON RPC
- Local web dashboard / POS endpoints
- Native PyQt6 desktop application
- PyInstaller/Inno Setup packaging scripts and CI workflows

### 7.2 Dependencies

Runtime dependencies are intentionally small: `ecdsa`, `cryptography`, `PyQt6`, `qrcode`, and `pillow` (plus build tooling for packaging).

### 7.3 Testing

The repository includes automated tests (`test_*.py`) covering chain behavior, P2P sync/reorg, mempool behavior, payments/RPC, GUI smoke checks, wallet encryption, and adversarial cases. Tests passing in one environment do not constitute a formal security proof.

### 7.4 Not implemented / known limits

The following are not implemented or not provided:

- No Script language / smart contracts
- No SPV / light clients
- No BIP32 chain-code mnemonic backup / BIP39 seed phrase
- No coinbase maturity rule (if not present in implementation)
- No formal security audit
- No independent node operator network at scale
- No exchange listing
- No market price

## 8. Security Considerations

This document makes no security claims.

The design includes proof-of-work block validity checks, transaction signature verification, UTXO validation, local wallet encryption, and optional encrypted P2P transport. These mechanisms are implementation features, not guarantees.

The design does not guarantee safety against software bugs, key loss, network attacks, operational mistakes, or economic attacks. The current network is small, and the software has not been independently security-audited. There has been no formal verification.

Users should not store value in Odicoin until an independent security audit has been performed. Back up `wallets.json` and `blockchain.json`, protect passwords, and do not expose local RPC/web interfaces to the public internet.

## 9. Related Work

- Nakamoto, S., "Bitcoin: A Peer-to-Peer Electronic Cash System" (2008).
- BIP 324: encrypted P2P transport (inspiration for opportunistic transport encryption).
- BIP 32: hierarchical deterministic wallets.
- BIP 21: URI scheme for Bitcoin payments.
- Tor Project: onion services and SOCKS5 proxying for network transport privacy.

## 10. Conclusion

Odicoin is a working proof-of-work cryptocurrency software project with a node, wallets, mining, P2P networking, Tor support, and desktop packaging. It is not a claim of market value, security certification, or investment suitability.

The software is complete. The network is small. The market does not exist.
