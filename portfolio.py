#!/usr/bin/env python3
"""Local portfolio view.

Shows the live CoinGecko prices for the real coins (stored in
portfolio_data.json) plus Odicoin, priced at `price_usd` from config.json.
Run: python3 portfolio.py [--odicoin-price X]
"""

import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent


def load_prices():
    return json.loads((BASE / "portfolio_data.json").read_text())


def main():
    prices = load_prices()
    config = json.loads((BASE / "config.json").read_text())

    odicoin_price = config.get("price_usd")
    if len(sys.argv) > 1 and sys.argv[1].startswith("--odicoin-price="):
        odicoin_price = float(sys.argv[1].split("=", 1)[1])

    if odicoin_price is None:
        print("Set 'price_usd' in config.json for Odicoin (or pass --odicoin-price=X)")
        return

    rows = [
        ("Bitcoin", "BTC", prices["bitcoin"]["usd"]),
        ("Basic Attention Token", "BAT", prices["basic-attention-token"]["usd"]),
        ("Solana", "SOL", prices["solana"]["usd"]),
        ("Dogecoin", "DOGE", prices["dogecoin"]["usd"]),
        ("Doodles", "DOOD", prices["doodles"]["usd"]),
        (config["name"], config["symbol"], odicoin_price),
    ]

    print("%-28s %-14s %s" % ("Asset", "Price (USD)", "Value (USD)"))
    total = 0.0
    for name, sym, price in rows:
        value = price  # one unit of each asset
        total += value
        print("%-28s %-14s %s" % (name, sym, format(value, ",.6f")))
    print("%-28s %-14s %s" % ("Total (one unit each)", "", format(total, ",.6f")))


if __name__ == "__main__":
    main()
