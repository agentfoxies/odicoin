"""Build scaffold smoke tests (no PyInstaller build)."""
import subprocess
import sys
from pathlib import Path


def main():
    root = Path(__file__).resolve().parent

    # launcher imports cleanly
    sys.path.insert(0, str(root))
    import build.launcher as launcher  # noqa: F401
    assert callable(launcher.main)

    # spec file exists and contains expected markers
    spec = (root / "build" / "odicoin.spec").read_text()
    for marker in ["Analysis(", "PYZ(", "EXE(", "COLLECT(", "coin.gui.main_window"]:
        assert marker in spec, marker

    # fetch script dry run
    r = subprocess.run(["bash", str(root / "build" / "fetch_tor.sh"), "--dry-run"],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    out = (r.stdout + r.stderr).lower()
    assert "dry run" in out
    assert "torproject.org" in out

    print("OK: build scaffold smoke test passed")


if __name__ == "__main__":
    main()
