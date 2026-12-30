"""Packaged launcher entry point for Odicoin desktop builds.

ODC_BUILD_MODE=seed|wallet (baked by build scripts) sets the default mode.
"""
from __future__ import annotations

import os
import sys

from coin.gui.app import run


def main():
    # Mode is informational for now; process manager / wizard read env.
    os.environ.setdefault("ODC_BUILD_MODE", os.environ.get("ODC_BUILD_MODE", "wallet"))
    os.environ.setdefault("ODC_SKIP_WIZARD", os.environ.get("ODC_SKIP_WIZARD", "0"))
    raise SystemExit(run(sys.argv[1:]))


if __name__ == "__main__":
    main()
