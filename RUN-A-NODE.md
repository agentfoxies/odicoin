# Run an Odicoin node

## Prefer not to use the terminal?

Use the Odicoin Desktop installer (Wallet or Seed mode) from [GitHub Releases](https://github.com/agentfoxies/odicoin/releases). See [RELEASES.md](RELEASES.md).

## Terminal setup

Requirements: **Python 3** + `ecdsa` + **Tor** (for `.onion` seed peers).

```bash
git clone https://github.com/agentfoxies/odicoin.git
cd odicoin && python3 -m pip install ecdsa
python3 -m coin serve --port 8333 --rpc-port 8433 --peer $(grep -Eo '[a-z2-7]{56}\.onion:[0-9]+' SEEDS.md | paste -sd, -)
```

That's it. Your node will:
- connect to the seed nodes listed in [`SEEDS.md`](SEEDS.md) over Tor,
- sync the chain,
- keep retrying seeds automatically if they restart,
- learn other peers from connected nodes (peer exchange / PEX),
- listen for P2P on `:8333` and local RPC on `127.0.0.1:8433`.

## Check it's working

```bash
python3 -m coin info
# or while the node is running:
python3 -c "from coin.rpc import rpc_call; print(rpc_call('127.0.0.1',8433,'getinfo'))"
```

You should see `peers` >= 1 once connected.

## Open the wallet dashboard (optional)

In another terminal:

```bash
python3 -m coin web --port 8080
```

Open http://127.0.0.1:8080/ — create a wallet, receive/send ODC, mine blocks.

## Tor

`.onion` peers need the Tor daemon (SOCKS5 on `127.0.0.1:9050`, the default).

| OS | Install / start |
|---|---|
| macOS | `brew install tor && brew services start tor` |
| Linux | `sudo apt install tor && sudo systemctl start tor` |
| Windows | [Tor Expert Bundle](https://www.torproject.org/download/tor/) — run `tor.exe` |

If your Tor SOCKS5 port is not 9050, add `--tor-proxy 127.0.0.1:9150` (or your port).

## Run a public seed (helps decentralize the network)

If you can keep a machine on:

1. Run Tor and add a hidden service (see `torrc.example`):
   ```
   HiddenServiceDir /var/lib/tor/odicoin/
   HiddenServicePort 8333 127.0.0.1:8333
   ```
2. Restart Tor and get your onion address:
   ```bash
   cat /var/lib/tor/odicoin/hostname
   ```
3. Start your node:
   ```bash
   python3 -m coin serve --port 8333 --rpc-port 8433 \
     --peer <existing-seeds-comma-separated> \
     --tor /var/lib/tor/odicoin
   ```
4. Open a PR adding your `address.onion:8333` to [`SEEDS.md`](SEEDS.md).

The more independent seeds in different locations, the less the network depends on any one machine.

## Notes

- `wallets.json` holds your wallet private keys. `blockchain.json` holds chain state. Back it up. Never share it.
- The node is the single writer of `blockchain.json` and `wallets.json` while running.
- Mining: `python3 -m coin mine --rpc 127.0.0.1:8433` (or the Mine button in the web dashboard).
