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
  longest-valid-chain fork choice, reorg support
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
- `coin/payment_server.py` — HTTP invoice API + minimal POS page
- `coin/cli.py` — command line interface
- `blockchain.json` — generated chain file (created automatically, gitignored)

## Running a node

    git clone https://github.com/agentfoxies/odicoin.git
    cd odicoin
    python3 -m pip install ecdsa

That's the only dependency. Then:

    python3 -m coin wallet new --name yourname
    python3 -m coin serve --port 8333 --rpc-port 8433 --peer substrate-measure.tun.ply.gg:25565

You can mine, send, and use the payment protocol from inside the `odicoin/`
folder. No installation step is needed — `python3 -m coin` finds the package
in the current directory.

## Quickstart

```bash
python3 -m coin wallet new --name alice
python3 -m coin wallet new --name bob
# copy the addresses from the output

python3 -m coin send <sender_address> <recipient_address> 250 --fee 10
python3 -m coin mine
python3 -m coin wallet list
