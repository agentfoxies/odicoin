"""Wizard/data-dir smoke test (offscreen)."""
import os
import sys
import tempfile
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("ODC_SKIP_WIZARD", "1")


def main():
    try:
        from PyQt6.QtWidgets import QApplication
    except Exception as e:
        print(f"SKIP: PyQt6 not available: {e}")
        return

    app = QApplication.instance() or QApplication([sys.argv[0], "-platform", "offscreen"])

    from coin.gui.data_dir import ensure_data_dir, default_chain_path, detect_import_candidates
    from coin.gui.wizard import FirstRunWizard, maybe_run_wizard

    tmp = Path(tempfile.mkdtemp())
    d = ensure_data_dir(tmp)
    assert (d / "tor").exists()
    assert (d / "tor/hs").exists()
    assert (d / "logs").exists()
    assert (d / "backups").exists()
    assert (d / "config.json").exists()
    assert (d / "seeds.txt").exists()

    # idempotent
    ensure_data_dir(d)
    assert (d / "config.json").exists()

    # wizard skip when blockchain exists
    (d / "blockchain.json").write_text("{}")
    assert maybe_run_wizard(d, seed_mode=False) is True

    # wizard renders
    tmp2 = Path(tempfile.mkdtemp())
    ensure_data_dir(tmp2)
    wiz = FirstRunWizard(data_dir=tmp2, seed_mode=True)
    assert wiz.pageIds()  # has pages
    wiz.close()

    # detect candidates function runs
    cands = detect_import_candidates()
    assert isinstance(cands, list)

    print("OK: GUI wizard/data_dir smoke test passed")


if __name__ == "__main__":
    main()
