# Odicoin Whitepaper

**A peer-to-peer payment coin with an integrated merchant protocol**

*Version 1.0*

---

## Abstract

Odicoin (ODC) is a proof-of-work cryptocurrency designed for one purpose: to
let people pay businesses, and businesses to accept the payment, with a
credible path to USD on both sides. This document describes the design, the
supply schedule, the payment protocol, and — honestly — what exists today
and what does not.

## 1. What Odicoin is

Odicoin is a Bitcoin-shaped chain with one addition: a payment protocol
built into the standard tooling.

- **Its own block chain.** No bridge, no wrapped token, no dependency on
  another coin.
- **A fixed supply.** ~21,370,000 ODC maximum (1M genesis, unspendable,
  plus ~20,370,000 mined over 6 halvings).
- **A halving schedule.** Block reward starts at 50 ODC and halves every
  210,000 blocks.
- **Signed transactions.** ECDSA on secp256k1, deterministic signatures,
  BIP-32-shaped addresses (`odc_` + base58check(pubkey_hash)).
- **A peer-to-peer network.** asyncio TCP, newline-JSON protocol, header-
  first sync, longest-valid-chain fork choice, reorg support.
- **A payment protocol.** `odc:` URIs (BIP 21 style), merchant invoices,
  and a minimal point-of-sale server.
- **A path to USD.** Via licensed third-party on-ramps (Section 5).

## 2. What Odicoin is not

- **Not an ICO.** No token sale, no pre-mine, no founder allocation. The
  genesis block's coinbase goes to the address `odc_genesis`, which has no
  known private key. Those coins are permanently unspendable.
- **Not a security.** No issuer, no common enterprise, no promise of profit.
- **Not a get-rich scheme.** Anyone claiming otherwise misrepresents the
  project.

## 3. Supply and economics

### 3.1 Maximum supply

| Component         | Amount (ODC) |
|-------------------|--------------|
| Genesis (burned)  | 1,000,000    |
| Mined, all epochs | ~20,370,000  |
| **Maximum**       | **~21,370,000** |

The max is approximate because halving uses integer arithmetic
(50 → 25 → 12 → 6 → 3 → 1 → 0), which mints slightly less than the
geometric series limit of 22,000,000.

### 3.2 Halving

Block reward starts at **50 ODC** and halves every **210,000 blocks**.
At 30-second blocks, that is one halving roughly every 73 days.

| Epoch | Reward (ODC) | Blocks   | Minted       |
|-------|--------------|----------|--------------|
| 1     | 50           | 210,000  | 10,500,000   |
| 2     | 25           | 210,000  | 5,250,000    |
| 3     | 12           | 210,000  | 2,520,000    |
| 4     | 6            | 210,000  | 1,260,000    |
| 5     | 3            | 210,000  | 630,000      |
| 6     | 1            | 210,000  | 210,000      |
| 7+    | 0            | —        | 0            |

### 3.3 Fees

Fees are voluntary. Miners select pending transactions by **fee rate**
(fee per byte), so a higher fee is confirmed sooner. The fee goes
entirely to the miner.

### 3.4 Difficulty

Difficulty adjusts every 60 blocks to keep average block time near
30 seconds. If blocks come too fast, the target shrinks; too slow, it
grows.

## 4. Payments

### 4.1 URI format

```text
odc:<address>?amount=<int>&label=<str>&memo=<str>&expires=<unix>
```

`amount` is in whole ODC (integer). `label`, `memo`, `expires` are
optional. This mirrors Bitcoin's BIP 21.

### 4.2 Merchant invoices

`POST /invoices` with `{"amount": N, ...}` returns:

```json
{ "id": "<8-byte hex>",
  "address": "odc_...", // fresh per invoice
  "amount": N,
  "uri": "odc:odc_...?amount=N",
  "status": "pending" }
```

`GET /invoices/<id>` returns current status: `pending`, `confirming`,
`paid`, `expired`. An invoice is `paid` when a transaction on-chain pays
at least `amount` to the invoice address with at least `min_confirmations`
(default 1) blocks confirmed.

### 4.3 POS demo

`python3 -m coin pos` starts a local HTTP server (`:8080` default) with a
page that creates invoices, displays the URI and address, and polls status
until paid. This is a demonstration — not a production POS.

## 5. The USD on-ramp

**This is the hard part, and it is not a software problem.**

Converting USD to ODC (or ODC to USD) means someone is taking custody of
customer funds. In the United States, that someone is a money services
business (FinCEN) and a money transmitter in every state they operate in.
State money transmitter licenses cost approximately $1M–$5M to obtain,
take 12–24 months, and require a compliance officer, an AML program,
surety bonds, and net-worth minimums.

### 5.1 How Bitcoin did it

Bitcoin did not solve this with software. It solved it with time and
third parties:

1. Two years with no exchange and no on-ramp (2008–2010).
2. Mt. Gox (2010) — a third party, not the protocol.
3. Coinbase (2012) — another third party, licensed as an MSB.
4. Kraken, Bitstamp, and eventually every major exchange.

Every one of these was a licensed third party, not the coin itself.

### 5.2 How Odicoin does it

The same way, at a different scale:

1. **First, the chain must exist and be verifiable.** It does. Two nodes
   run on two machines and agree on a chain.
2. **Second, someone licensed must be willing to hold ODC and exchange it
   for USD.** That someone is a swap service, an exchange, or a payment
   processor, in the jurisdictions they serve.
3. **Third, the coin must have liquidity.** Liquidity comes from users,
   which requires the coin to be listed, which requires the coin to exist
   and be useful.

**Odicoin is at step 1.** Steps 2 and 3 are licensing, legal, and market
problems — not software.

### 5.3 What this repository provides toward that

- The `odc:` URI protocol.
- A working invoice API.
- A POS page a partner can integrate against.
- A chain that can be independently verified.

**It does not provide:** the licenses, the liquidity, the market maker,
or the legal opinion.

## 6. Mining

Permissionless. Anyone can run `python3 -m coin mine` and receive the
block reward. There is no pool, no whitelist, no foundation allocation.
Mining is CPU-friendly by design; difficulty adjusts.

**Honest note:** a chain's security is proportional to its hashpower. A
chain with 0.0001% of Bitcoin's hashpower has 0.0001% of Bitcoin's
security. This is a property of all new chains, not a defect of Odicoin.

## 7. Network

Asyncio TCP with newline-JSON messages: `version`, `getheaders` /
`headers`, `inv` / `getdata`, `block`, `tx`, `getblocks`. Fork choice:
longest valid chain. Reorgs replay from the common ancestor.

**Current scale:** the network is exactly as large as the set of people
running `python3 -m coin serve`. There is no seed-node list, no DNS
bootstrap, no block explorer. These are on the roadmap.

## 8. Roadmap

**Software (this repository):**

- [ ] SPV / light client (header-only verification)
- [ ] `getblock` by hash, merkle proofs
- [ ] Encrypted wallet file format
- [ ] DNS seed nodes, addr gossip
- [ ] RBF (replace-by-fee)
- [ ] Compact blocks (BIP 152)

**Network (not code):**

- [ ] Second independent node operator
- [ ] First merchant accepting ODC
- [ ] First exchange listing
- [ ] Third-party review of this document

**Legal (not code):**

- [ ] Legal opinion on ODC's status in a relevant jurisdiction
- [ ] Partnership agreement with a licensed on-ramp
- [ ] AML/KYC program (delegated to partner)

## 9. Conclusion

Odicoin is a working proof-of-work chain with a payment protocol. It is
not a currency yet — a currency is chain + users + legal standing +
market. Odicoin has one of four. The other three are decisions other
people make.

**The software is done. The money isn't. The money was never going to be
a software problem.**
