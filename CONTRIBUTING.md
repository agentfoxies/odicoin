# Contributing to Odicoin

Odicoin is a small, auditable proof-of-work coin. The most valuable contributions are the boring ones: run a node, find bugs, and propose small fixes.

## Ways to help

- **Run a node.** The network gets stronger with every independent node. See [RUN-A-NODE.md](RUN-A-NODE.md).
- **Run a seed.** If you can keep a machine online, publish a Tor onion and add it to [SEEDS.md](SEEDS.md).
- **Report bugs.** Open a GitHub issue with what you did, what you expected, and what happened. Include logs (`.run/node.log` / `.run/web.log`) and your OS/Python version.
- **Propose changes.** Small, focused PRs are easiest to review. For protocol/consensus changes, open an issue first — a bad change can fork the network.
- **Review security.** The code is intentionally small (`coin/` is plain Python stdlib + `ecdsa`). Read it, try to break it, report what you find.

## Local setup

```bash
git clone https://github.com/agentfoxies/odicoin.git
cd odicoin
python3 -m pip install ecdsa
```

## Running tests

```bash
for t in test_*.py; do python3 "$t"; done
```

All tests should pass before and after a change. Add a test when you fix a bug.

## Guidelines

- Keep it simple. No new runtime dependencies unless there is a strong reason.
- Do not commit `blockchain.json`, `invoices.json`, `hd_state.json`, `.run/`, `dist/`, or `backups/` — they contain local state and/or private keys.
- Consensus rules (`coin/core.py` block/tx validation, difficulty, supply) must remain compatible with existing chains, or be introduced as an explicit, versioned upgrade.
- P2P changes should be tolerant of old nodes (ignore unknown message types, keep message format backward compatible).
- Don't weaken validation, signature checks, or the "node is the single writer of blockchain.json" rule.

## Reporting a security issue

If you find a vulnerability that could steal funds or break consensus, please report it privately to the maintainers before opening a public issue.
