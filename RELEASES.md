# Releases / Desktop packaging (native Qt)

This repo now includes a native PyQt6 desktop GUI (`python3 -m coin gui`).

## What is implemented in source

- Native Qt main window (Overview/Send/Receive/Transactions/Mining tabs)
- RPC client + background workers for mine/send
- QR receive address
- Existing HTTP dashboard remains available (`python3 -m coin web`)
- P2P encryption, wallet encryption, reconnect/PEX, oversized-tx protection

## Packaging target (spec)

Four installers:
- `Odicoin-Seed-macOS.dmg`
- `Odicoin-Wallet-macOS.dmg`
- `Odicoin-Seed-Windows-Setup.exe`
- `Odicoin-Wallet-Windows-Setup.exe`

Bundle target: Python + coin code + PyQt6 + qrcode/pillow (+ Tor for Seed).  
Expected size: ~40-60 MB (native Qt, no WebEngine).

## Build (scaffold / manual)

macOS (developer machine):
```bash
python3 -m pip install pyinstaller PyQt6 qrcode[pil] pillow
pyinstaller --noconfirm --windowed --name Odicoin \
  --collect-all PyQt6 --collect-all qrcode \
  -m coin.gui.app
```

Windows (developer machine):
```powershell
py -m pip install pyinstaller PyQt6 qrcode[pil] pillow
pyinstaller --noconfirm --windowed --name Odicoin --collect-all PyQt6 --collect-all qrcode -m coin.gui.app
```

Then package with `create-dmg` (macOS) / Inno Setup (Windows) and include Tor binaries for Seed builds.

## Notes

- Installers were not built in this environment (no PyInstaller/CI build run here). Source + tests are ready.
- Do not bundle `blockchain.json` / wallet secrets.
- Keep the HTTP dashboard for scripting/browser use: "Open Web Dashboard" in Help.
