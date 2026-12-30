# Changelog

## v1.0.0 (unreleased)

### Desktop
- Native PyQt6 desktop GUI (no WebEngine): Overview/Send/Receive/Transactions/Mining tabs.
- RPC client + background workers for mine/send.
- Basic first-run wizard and platform data dir scaffold.
- Process manager scaffold for Tor/node child processes.
- Build scaffolding (PyInstaller spec, macOS/Windows scripts, Inno Setup, CI workflow).

### Fixes / improvements
- Continuous mining toggle (Start/Stop) with session stats.
- Send preflight size estimate using node UTXOs (plus clear node-side validation).
- Wallet encrypt menu now performs file-based encryption (stop node first; restart with password).
- `wallet change-password` CLI command.
- `listunspent` RPC and `listtransactions` offset support.

### Security / protocol (previous)
- Wallet encryption at rest (AES-256-GCM + PBKDF2-SHA256).
- Encrypted P2P transport (X25519 + HKDF + ChaCha20-Poly1305, auto fallback).
- PEX + multi-seed support, auto-reconnect.
- Oversized tx rejection / mining freeze fix.
