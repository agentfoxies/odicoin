"""Packaged launcher entry point for Odicoin desktop builds.

ODC_BUILD_MODE=seed|wallet (baked by build scripts) sets the default mode.
"""
from __future__ import annotations

import os
import sys


def main():
    # Support frozen packaged node subprocess: `Odicoin --internal-node serve ...`
    if len(sys.argv) > 1 and sys.argv[1] == "--internal-node":
        from coin.cli import main as coin_main
        sys.argv = [sys.argv[0]] + sys.argv[2:]
        coin_main()
        return

    mode = os.environ.get("ODC_BUILD_MODE", "wallet").strip().lower()
    os.environ.setdefault("ODC_BUILD_MODE", mode)
    # Managed mode: launcher starts Tor/node and then the GUI.
    os.environ.setdefault("ODC_MANAGED", "1")
    if mode == "seed":
        os.environ.setdefault("ODC_SEED_MODE", "1")

    from coin.gui.app import run
    raise SystemExit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
