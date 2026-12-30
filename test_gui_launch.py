"""GUI launch smoke test (offscreen). Skips if Qt offscreen unavailable."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

def main():
    try:
        from PyQt6.QtWidgets import QApplication
    except Exception as e:
        print(f"SKIP: PyQt6 not available: {e}")
        return

    app = QApplication.instance() or QApplication([sys.argv[0], "-platform", "offscreen"])
    try:
        from coin.gui.rpc_client import RpcClient
        from coin.gui.main_window import MainWindow
        rpc = RpcClient("127.0.0.1", 65530)  # no node; UI should still construct
        win = MainWindow(rpc=rpc, dashboard_url="http://127.0.0.1:8080")
        assert win.tabs.count() == 5
        names = [win.tabs.tabText(i) for i in range(win.tabs.count())]
        assert names == ["Overview", "Send", "Receive", "Transactions", "Mining"], names
        # status bar labels exist
        assert win.lbl_height.text()
        win.close()
        print("OK: GUI launch smoke test passed (5 tabs, window constructed)")
    except Exception as e:
        msg = str(e)
        if "could not connect to display" in msg.lower() or "platform plugin" in msg.lower():
            print(f"SKIP: Qt platform unavailable: {e}")
            return
        raise


if __name__ == "__main__":
    main()
