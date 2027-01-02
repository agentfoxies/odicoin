"""Platform data directory helpers for the desktop app."""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


APP_NAME = "Odicoin"


def get_data_dir() -> Path:
    env = os.environ.get("ODC_DATA_DIR")
    if env:
        return Path(env).expanduser()
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    if os.name == "nt":
        base = os.environ.get("APPDATA") or str(home / "AppData" / "Roaming")
        return Path(base) / APP_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(home / ".local" / "share")
    return Path(base) / "odicoin"


def _repo_root() -> Path:
    # .../coin/gui/data_dir.py -> repo root
    return Path(__file__).resolve().parents[2]


def _bundled_resource(name: str) -> Path | None:
    # PyInstaller onefile/onedir extracts to sys._MEIPASS
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        p = Path(meipass) / name
        if p.exists():
            return p
    # source/dev
    p = _repo_root() / name
    if p.exists():
        return p
    return None


def ensure_data_dir(data_dir: Path | None = None) -> Path:
    d = (data_dir or get_data_dir()).expanduser()
    d.mkdir(parents=True, exist_ok=True)
    for sub in ("tor", "tor/hs", "logs", "backups"):
        (d / sub).mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except Exception:
        pass

    # Copy defaults only on first run (never overwrite).
    cfg_dst = d / "config.json"
    if not cfg_dst.exists():
        cfg_src = _bundled_resource("config.json")
        if cfg_src and cfg_src.exists():
            shutil.copy2(cfg_src, cfg_dst)
    seeds_dst = d / "seeds.txt"
    if not seeds_dst.exists():
        seeds_md = _bundled_resource("SEEDS.md")
        if seeds_md and seeds_md.exists():
            seeds_dst.write_text(seeds_md.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            seeds_dst.write_text("", encoding="utf-8")
    return d


def default_chain_path(data_dir: Path | None = None) -> Path:
    return ensure_data_dir(data_dir) / "blockchain.json"


def detect_import_candidates() -> list[Path]:
    home = Path.home()
    candidates = [
        home / "crypto-coin" / "blockchain.json",
        home / "odicoin" / "blockchain.json",
        Path.cwd() / "blockchain.json",
    ]
    out = []
    seen = set()
    for p in candidates:
        try:
            rp = p.resolve()
        except Exception:
            rp = p
        if rp in seen:
            continue
        seen.add(rp)
        if p.exists() and p.is_file():
            out.append(p)
    return out
