# Odicoin Releases

Native PyQt6 desktop app (no embedded webview). The HTTP dashboard remains available for browser/scripting use.

## Artifacts (target)

- `Odicoin-Seed-macOS-<ver>.dmg` — Seed node (runs Tor hidden service)
- `Odicoin-Wallet-macOS-<ver>.dmg` — Wallet/mining node (no Tor hidden service required)
- `Odicoin-Seed-Setup-<ver>.exe` — Windows seed node
- `Odicoin-Wallet-Setup-<ver>.exe` — Windows wallet
- `SHA256SUMS.txt`

## Install

### macOS
1. Download the `.dmg` for your mode.
2. Open it and drag `Odicoin` to Applications.
3. First launch on unsigned builds: right-click app → **Open** (Gatekeeper).

### Windows
1. Download the `Setup.exe` for your mode.
2. Run installer (per-user, no admin required).
3. Launch Odicoin from Start Menu/Desktop.

## First run

- Data dir: `~/Library/Application Support/Odicoin/` (macOS), `%APPDATA%\Odicoin\` (Windows), `~/.local/share/odicoin/` (Linux). Back up both `wallets.json` and `blockchain.json`.
- Wizard can import an existing `blockchain.json`, set an optional wallet password, and prepares mode defaults.
- Seed mode: Tor hidden service is created; onion address appears after Tor starts.
- Wallet mode: connects to seeds from `SEEDS.md`/`seeds.txt`.

## Build from source (developers)

```bash
python3 -m pip install -e '.[gui]' pyinstaller
# macOS
bash build/build_macos.sh v0.1.0
# Windows
powershell -ExecutionPolicy Bypass -File build/build_windows.ps1 -Version v0.1.0
```

CI workflow: `.github/workflows/release.yml` builds on tag push (`v*`) and publishes artifacts + checksums.

## Notes

- Native Qt (no QtWebEngine) for smaller bundle and faster launch.
- Do not bundle or share `blockchain.json` / wallet secrets.
- Local RPC/web remain local interfaces; do not expose publicly.
