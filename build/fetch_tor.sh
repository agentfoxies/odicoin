#!/usr/bin/env bash
set -euo pipefail
# Downloads Tor Expert Bundle into build/cache/tor/
# Usage:
#   bash build/fetch_tor.sh [version] [--dry-run]
# Env:
#   ODC_TOR_SHA256  optional expected sha256 for the downloaded bundle

VERSION="16.0.4"
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --dry-run) DRY_RUN=1 ;;
    *) VERSION="$arg" ;;
  esac
done

OS="$(uname -s | tr '[:upper:]' '[:lower:]')"
ARCH="$(uname -m)"
case "$OS" in
  darwin)
    case "$ARCH" in
      arm64) BUNDLE_ARCH="macos-aarch64" ;;
      x86_64) BUNDLE_ARCH="macos-x86_64" ;;
      *) echo "Unsupported macOS arch: $ARCH" >&2; exit 1 ;;
    esac
    ;;
  linux)
    case "$ARCH" in
      aarch64|arm64) BUNDLE_ARCH="linux-aarch64" ;;
      x86_64) BUNDLE_ARCH="linux-x86_64" ;;
      *) echo "Unsupported Linux arch: $ARCH" >&2; exit 1 ;;
    esac
    ;;
  mingw*|msys*|cygwin*)
    BUNDLE_ARCH="windows-x86_64" ;;
  *)
    echo "Unsupported OS: $OS" >&2; exit 1 ;;
esac

BUNDLE="tor-expert-bundle-${BUNDLE_ARCH}-${VERSION}.tar.gz"
URL="https://archive.torproject.org/tor-package-archive/torbrowser/${VERSION}/${BUNDLE}"

if [ "$DRY_RUN" = "1" ]; then
  echo "DRY RUN: would download Tor Expert Bundle"
  echo "Version: $VERSION"
  echo "Arch: $BUNDLE_ARCH"
  echo "URL: $URL"
  exit 0
fi

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OUT="$ROOT/build/cache/tor"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

echo "Downloading $URL"
curl -L --fail -o "$TMP/$BUNDLE" "$URL"

ACTUAL_SHA=$(shasum -a 256 "$TMP/$BUNDLE" | awk '{print $1}')
if [ -n "${ODC_TOR_SHA256:-}" ]; then
  if [ "$ACTUAL_SHA" != "$ODC_TOR_SHA256" ]; then
    echo "SHA256 mismatch: expected $ODC_TOR_SHA256 got $ACTUAL_SHA" >&2
    exit 1
  fi
  echo "SHA256 verified: $ACTUAL_SHA"
else
  echo "WARNING: no ODC_TOR_SHA256 provided; downloaded SHA256=$ACTUAL_SHA"
  echo "Verify this against official Tor Project release metadata before public release."
fi

mkdir -p "$OUT"
rm -rf "$TMP/extract"
mkdir -p "$TMP/extract"
tar -xzf "$TMP/$BUNDLE" -C "$TMP/extract"

if [ ! -f "$TMP/extract/tor/tor" ] && [ ! -f "$TMP/extract/tor/tor.exe" ]; then
  echo "Tor binary not found in extracted bundle" >&2
  exit 1
fi

cp -R "$TMP/extract/tor/"* "$OUT/"
chmod +x "$OUT/tor" 2>/dev/null || true
echo "Tor bundle extracted to $OUT"
ls -lh "$OUT" | head -20
