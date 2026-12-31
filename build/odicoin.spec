# PyInstaller spec (scaffold). Build on target OS.
# Example:
#   pyinstaller --noconfirm build/odicoin.spec
import os
from PyInstaller.utils.hooks import collect_all

block_cipher = None
mode = os.environ.get('ODC_BUILD_MODE', 'wallet')
name = 'Odicoin-Seed' if mode == 'seed' else 'Odicoin-Wallet'

datas = [
    ('../config.json', '.'),
    ('../SEEDS.md', '.'),
    ('../WHITEPAPER.md', '.'),
    ('../README.md', '.'),
]
binaries = []
# Optional bundled Tor: place extracted Tor expert bundle contents in build/cache/tor/
# Includes tor binary + bundled dylibs (e.g. libevent) + pluggable transports.
tor_cache = os.path.join(SPECPATH, 'cache', 'tor')
if os.path.isdir(tor_cache):
    for root, _dirs, files in os.walk(tor_cache):
        for fn in files:
            src = os.path.join(root, fn)
            rel = os.path.relpath(root, tor_cache)
            dest = os.path.join('tor', rel) if rel != '.' else 'tor'
            # dylibs/binaries go to binaries; keep everything as binaries to preserve perms.
            binaries.append((src, dest))

hiddenimports = [
    'coin', 'coin.cli', 'coin.core', 'coin.crypto', 'coin.p2p', 'coin.p2p_crypto',
    'coin.rpc', 'coin.tor', 'coin.payments', 'coin.payment_server', 'coin.hd',
    'coin.wallet_crypto',
    'coin.gui', 'coin.gui.app', 'coin.gui.main_window', 'coin.gui.rpc_client',
    'coin.gui.worker', 'coin.gui.data_dir', 'coin.gui.wizard', 'coin.gui.process_manager',
    'coin.gui.tabs', 'coin.gui.tabs.overview_tab', 'coin.gui.tabs.send_tab',
    'coin.gui.tabs.receive_tab', 'coin.gui.tabs.transactions_tab', 'coin.gui.tabs.mining_tab',
    'ecdsa', 'cryptography', 'qrcode', 'PIL',
]

tmp = []
for pkg in ('qrcode',):
    try:
        d,b,h = collect_all(pkg)
        datas += d; binaries += b; hiddenimports += h
    except Exception:
        pass

a = Analysis(
    ['launcher.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    excludes=['tkinter', 'PyQt6.QtWebEngine', 'PyQt6.QtWebEngineCore', 'PyQt6.QtWebEngineWidgets', 'tests'],
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=name, debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=False)
coll = COLLECT(exe, a.binaries, a.zipfiles, a.datas, strip=False, upx=False, name=name)
