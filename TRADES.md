# Odicoin Trades

Public log of real-world trades using ODC. Each entry: date, what was
exchanged, amount of ODC, both parties (addresses), txid.

**No price is implied.** These are individual voluntary trades — not a market.

| Date | Seller | Buyer | Item | ODC | Txid |
|------|--------|-------|------|-----|------|
|      |        |       |      |     |      |

## How to add a trade

1. Agree on what's being sold and how much ODC it costs.
2. Seller creates an invoice (`python3 -m coin pos`) or shares their address.
3. Buyer sends ODC (`python3 -m coin send ...`), a block is mined.
4. Both confirm the txid.
5. Open a PR adding a row above.

Addresses are public. **Never put a private key or secret in this file.**
