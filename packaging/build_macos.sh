#!/bin/bash
# Build Odicoin.app, "Stop Odicoin.app" and Odicoin.dmg into dist/.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
DIST="${DIST_DIR:-$ROOT/dist}"
WORK="$DIST/.macos-build"
VERSION="${ODICOIN_VERSION:-1.1.0}"
PY="${PYTHON:-python3}"

rm -rf "$WORK"
mkdir -p "$WORK/dmg" "$DIST"

# ---- icon -------------------------------------------------------------
ICNS="$WORK/Odicoin.icns"
ICONSET="$WORK/Odicoin.iconset"
mkdir -p "$ICONSET"
"$PY" "$HERE/macos/make_icon.py" "$WORK/icon_1024.png" >/dev/null
for spec in "16 icon_16x16.png" "32 icon_16x16@2x.png" "32 icon_32x32.png" \
            "64 icon_32x32@2x.png" "128 icon_128x128.png" "256 icon_128x128@2x.png" \
            "256 icon_256x256.png" "512 icon_256x256@2x.png" "512 icon_512x512.png" \
            "1024 icon_512x512@2x.png"; do
    size="${spec%% *}"
    name="${spec#* }"
    /usr/bin/sips -z "$size" "$size" "$WORK/icon_1024.png" --out "$ICONSET/$name" >/dev/null
done
/usr/bin/iconutil -c icns "$ICONSET" -o "$ICNS"

# ---- app bundles ------------------------------------------------------
make_app() {
    local display="$1" exe="$2" bundle_id="$3"
    local app="$WORK/$display.app"
    mkdir -p "$app/Contents/MacOS" "$app/Contents/Resources"
    cp "$HERE/macos/launcher.sh" "$app/Contents/MacOS/$exe"
    chmod 755 "$app/Contents/MacOS/$exe"
    sed -e "s|@DISPLAY_NAME@|$display|g" \
        -e "s|@EXECUTABLE@|$exe|g" \
        -e "s|@BUNDLE_ID@|$bundle_id|g" \
        -e "s|@VERSION@|$VERSION|g" \
        "$HERE/macos/Info.plist" > "$app/Contents/Info.plist"
    cp "$ICNS" "$app/Contents/Resources/Odicoin.icns"
    /usr/bin/codesign --force --deep --sign - "$app" >/dev/null 2>&1 || true
    printf '%s\n' "$app"
}

APP_MAIN="$(make_app "Odicoin" "Odicoin" "local.odicoin.launcher")"
APP_STOP="$(make_app "Stop Odicoin" "StopOdicoin" "local.odicoin.stop")"

for app in "$APP_MAIN" "$APP_STOP"; do
    base="$(basename "$app")"
    rm -rf "$DIST/$base" "$WORK/dmg/$base"
    /usr/bin/ditto "$app" "$DIST/$base"
    /usr/bin/ditto "$app" "$WORK/dmg/$base"
done

cat > "$WORK/dmg/Read Me.txt" <<'EOF'
Odicoin for macOS
=================

1. Drag "Odicoin" and "Stop Odicoin" into Applications.
2. Keep the coin folder at ~/crypto-coin (the launcher looks there,
   or wherever ODICOIN_HOME points).
3. Double-click "Odicoin". It starts Tor if needed, the node, and the
   web dashboard in the background, then opens http://127.0.0.1:8080/
   in your default browser. If they are already running, it just opens
   the page.
4. Double-click "Stop Odicoin" to stop the node and dashboard. Tor keeps
   running.
5. In the dashboard, Wallet tab -> "Create wallet" makes a new account
   (stored only in your own blockchain.json - back it up).

The app is ad-hoc signed (not notarized). The first time you open a copy
that came from a download, right-click it and choose Open.

Logs: ~/crypto-coin/.run/node.log and ~/crypto-coin/.run/web.log
Needs: Python 3 with the ecdsa package; Tor via Homebrew for the onion
seed (brew install tor && brew services start tor).
EOF

rm -f "$DIST/Odicoin.dmg"
/usr/bin/hdiutil create -volname "Odicoin" -srcfolder "$WORK/dmg" \
    -ov -format UDZO "$DIST/Odicoin.dmg" >/dev/null
rm -rf "$WORK"
echo "built:"
ls -lh "$DIST/Odicoin.dmg" "$DIST/Odicoin.app" "$DIST/Stop Odicoin.app"
