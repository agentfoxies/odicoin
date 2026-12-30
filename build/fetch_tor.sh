#!/usr/bin/env bash
set -euo pipefail
# Scaffold: downloads Tor Expert Bundle into build/cache/tor/
# Real use: verify SHA256 against torproject.org published values.
OS="${1:-$(uname -s | tr '[:upper:]' '[:lower:]')}"
URL="https://www.torproject.org/download/tor/ (use OS-specific expert bundle)"
if [ "${2:-}" = "--dry-run" ] || [ "${1:-}" = "--dry-run" ]; then
  echo "DRY RUN: would download Tor Expert Bundle for $OS"
  echo "URL: $URL"
  exit 0
fi
echo "Download Tor Expert Bundle manually and place tor binary in build/cache/tor/ (verify SHA256)."
echo "Expected source: https://www.torproject.org/download/tor/"
