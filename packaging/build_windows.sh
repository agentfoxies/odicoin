#!/bin/bash
# Cross-compile Odicoin.exe (and Stop Odicoin.exe) with mingw-w64 into dist/windows,
# then zip them for copying to the Windows PC.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
DIST="${DIST_DIR:-$ROOT/dist}"
OUT="$DIST/windows"
CC="${MINGW_CC:-x86_64-w64-mingw32-gcc}"

if ! command -v "$CC" >/dev/null 2>&1; then
    echo "error: $CC not found. Install it with: brew install mingw-w64" >&2
    exit 1
fi

rm -rf "$OUT"
mkdir -p "$OUT"
"$CC" -O2 -Wall -Wextra -Wno-format-truncation -mwindows -static \
    -o "$OUT/Odicoin.exe" "$HERE/windows/launcher.c" \
    -lws2_32 -lshell32 -luser32 -ladvapi32
cp "$OUT/Odicoin.exe" "$OUT/Stop Odicoin.exe"
cp "$HERE/windows/README-Windows.txt" "$OUT/README-Windows.txt"

rm -f "$DIST/Odicoin-Windows.zip"
(cd "$OUT" && /usr/bin/zip -q -r "$DIST/Odicoin-Windows.zip" .)
echo "built:"
file "$OUT/Odicoin.exe"
ls -lh "$OUT/Odicoin.exe" "$OUT/Stop Odicoin.exe" "$DIST/Odicoin-Windows.zip"
