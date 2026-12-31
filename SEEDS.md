# Odicoin seed nodes

Seeds are the first contact points for a new node. After connecting, nodes also
learn more peers automatically via peer exchange (PEX), so the network does not
depend on any single seed long-term.

## Current seeds

One per line, `host:port` (add your own via PR if you run a stable node):

```
zfqwoqovfj3krfe7vqy7b3kpfiqoeupppg72yxjmukcqi2eg5w4mx4qd.onion:8333
5m6tlvgmgwofe232mmhx3z4sy3snhcs7eedsogk7vnbao6lbd7ewu5id.onion:8333
```

## Connect using all seeds

```bash
python3 -m coin serve --port 8333 --rpc-port 8433 \
  --peer $(grep -Eo '[a-z2-7]{56}\.onion:[0-9]+|[A-Za-z0-9.-]+:[0-9]+' SEEDS.md | paste -sd, -)
```

Or pass them explicitly (comma-separated or repeated `--peer`):

```bash
python3 -m coin serve --port 8333 --rpc-port 8433 \
  --peer seed1.onion:8333,seed2.onion:8333,seed3.onion:8333
```

`.onion` peers auto-use Tor SOCKS5 on `127.0.0.1:9050` (override with
`--tor-proxy HOST:PORT`).

## Run a seed

See [RUN-A-NODE.md](RUN-A-NODE.md#run-a-public-seed-helps-decentralize-the-network).
Add your address here in a PR with: region, uptime expectation, and contact.
