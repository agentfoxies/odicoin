#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
VER="${1:-dev}"
mkdir -p dist

python3 -m pip install -e '.[gui]' pyinstaller create-dmg >/dev/null || true

for MODE in wallet seed; do
  export ODC_BUILD_MODE="$MODE"
  NAME="Odicoin-Wallet"
  [ "$MODE" = "seed" ] && NAME="Odicoin-Seed"
  rm -rf build/pyi-"$MODE" dist/"$NAME"
  python3 -m PyInstaller --noconfirm --distpath dist --workpath build/pyi-"$MODE" build/odicoin.spec
  DMG="dist/${NAME}-macOS-${VER}.dmg"
  rm -f "$DMG"
  if command -v create-dmg >/dev/null 2>&1; then
    create-dmg --volname "$NAME" "$DMG" "dist/$NAME" || hdiutil create -volname "$NAME" -srcfolder "dist/$NAME" -ov -format UDZO "$DMG"
  else
    hdiutil create -volname "$NAME" -srcfolder "dist/$NAME" -ov -format UDZO "$DMG"
  fi
  echo "Built $DMG"
done

(cd dist && shasum -a 256 Odicoin-*-"${VER}".dmg > SHA256SUMS.txt)
