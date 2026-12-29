# Odicoin — a tiny proof-of-work cryptocurrency (Bitcoin-style)

A minimal cryptocurrency engine modeled on Bitcoin. It uses only the Python
standard library plus the [`ecdsa`](https://pypi.org/project/ecdsa/) package
for keys and signatures.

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
- **Full validation on load**: the chain is replayed and every block checked
  (PoW, previous-hash links, signatures, UTXO coverage, coinbase values)
- **Difficulty adjustment**: every `adjust_interval` blocks, the target is
  rescaled so blocks target ~`block_time` seconds

## Files

- `config.json` — coin parameters
- `coin/crypto.py` — ECDSA keys, addresses, sign/verify helpers
- `coin/core.py` — blockchain engine (wallets, UTXOs, signed transactions,
  PoW mining, validation, persistence)
- `coin/cli.py` — command line interface
- `portfolio.py`, `portfolio_data.json` — local portfolio view (live CoinGecko
  prices for BTC/BAT/SOL/DOGE/DOOD plus Odicoin's configured price)
- `blockchain.json` — generated chain file (created automatically)

## Installation (optional)

The commands below assume you run them from the project folder. To use
`python3 -m coin` from anywhere:

```bash
python3 -m pip install -e /Users/malek/crypto-coin
```

The chain file (`blockchain.json`) is always stored in the project folder.

## Quickstart

```bash
python3 -m coin wallet new --name alice
python3 -m coin wallet new --name bob
# copy the addresses from the output
# the miner wallet (name=miner) holds the initial supply

python3 -m coin send <miner_address> <bob_address> 250 --fee 10
python3 -m coin mine
python3 -m coin balance
```

## Commands

- `python3 -m coin wallet new [--name N]` — create a wallet (prints address + secret)
- `python3 -m coin wallet list` — list wallets and their UTXO-based balances
- `python3 -m coin send SENDER RECIPIENT AMOUNT [--fee N]` — create a signed transaction (pending until mined)
- `python3 -m coin mine` — mine a block (proof-of-work). Pending transactions go into the block; the miner receives the block reward plus all transaction fees.
- `python3 -m coin balance [ADDRESS]` — show a wallet's balance (all, or one wallet)
- `python3 -m coin info` — show coin info
- `python3 -m coin save [--file PATH]`
- `python3 -m coin load [--file PATH]`

## Configuration (`config.json`)

- `name` / `symbol`: display name of the coin
- `difficulty`: number of leading zero nibbles; the mining target is derived as `"0"*difficulty + "f"*(64-difficulty)`, i.e. the block hash must be numerically below that target
- `block_reward`: coins paid to the miner for each mined block (before fees)
- `initial_supply`: coins minted in the genesis coinbase (given to the miner wallet)
- `miner`: name (or address) of the miner wallet
- `block_time`: target time per block (used by difficulty adjustment)
- `adjust_interval`: every this many blocks, the target is rescaled

## P2P nodes

`python3 -m coin serve [--port P] [--peer host:port]` runs a node (asyncio, newline-delimited JSON). Two nodes can sync:

```bash
# terminal 1
python3 -m coin serve --port 8333
# terminal 2
python3 -m coin serve --port 8334 --peer 127.0.0.1:8333
# terminal 3 (CLI, same folder)
python3 -m coin mine
```

The node picks up new blocks/txs from `blockchain.json` via a file watcher.

## Portfolio view (local)

`portfolio.py` shows the live CoinGecko prices for Bitcoin (BTC), Basic Attention
Token (BAT), Solana (SOL), Dogecoin (DOGE) and Doodles (DOOD) (stored in
`portfolio_data.json`), plus Odicoin (ODC) at the price set by `price_usd`
in `config.json`:

```bash
python3 portfolio.py
```

Run `python3 portfolio.py --odicoin-price=X` to override Odicoin's price.

Note: Odicoin has no real market price; set `price_usd` in config.json to the
value you want to display.

## How it works (simplified, Bitcoin-style)

- Wallet addresses are `odc_...` addresses derived from an ECDSA public key
  (`hash160(pubkey) || hash256(hash160(pubkey)))[:4]`, base58-encoded).
- Balances come from **unspent transaction outputs (UTXOs)**: an output is
  spendable until a transaction spends it.
- `send` selects the sender's UTXOs, creates a transaction with
  `inputs = selected (txid, vout)`, `outputs = [(recipient, amount),
  (sender, change)]`, and signs each input with the sighash of the
  transaction using the sender's pubkey.
- `mine()` builds a block containing all pending transactions plus a
  **coinbase** (no inputs, output to the miner of `block_reward + sum(fees)`),
  finds a nonce with `int(hash, 16) < target`, appends it to the chain, and
  marks the block's transaction outputs as unspent.
- Each block stores the hash of the previous block. On load, the whole chain
  is replayed: every block is checked for PoW, hash correctness, previous-hash
  links, input signatures, UTXO coverage, and coinbase values.

Limitations: single node, no networking.
