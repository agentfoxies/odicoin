Odicoin launcher for Windows
============================

Files:
  Odicoin.exe        - start everything and open the dashboard
  Stop Odicoin.exe   - stop the Odicoin node and dashboard

Setup (once):
  1. Put both .exe files in your odicoin folder (usually
     C:\Users\hmawg\odicoin). They also work from the Desktop if the
     folder is at C:\Users\<you>\odicoin.
  2. Make sure the folder has the latest code:
       cd C:\Users\hmawg\odicoin
       git pull
  3. Python 3 with the 'ecdsa' package must be installed (it already is
     if you ran "python -m coin ..." by hand):
       python -m pip install ecdsa

Starting:
  Double-click Odicoin.exe. It will:
    - start Tor if SOCKS on 127.0.0.1:9050 is not already running
      (it looks for tor.exe next to the exe, in the odicoin folder, or
      in a folder with "tor" in its name under your Desktop; you can
      also set ODICOIN_TOR to the full path of tor.exe)
    - start exactly one node: port 8334, RPC 8434, peer = Mac onion seed
    - start the web dashboard on http://127.0.0.1:8080/
    - open the dashboard in your default browser
  If the node or dashboard is already running, it is left alone and the
  browser is just opened again.

Stopping:
  Double-click Stop Odicoin.exe to stop the Odicoin node and dashboard.
  Tor is left running.

Logs:
  <odicoin folder>\.run\node.log
  <odicoin folder>\.run\web.log
  <odicoin folder>\.run\tor.log

New account:
  Open the dashboard -> Wallet tab -> "Create wallet" (name optional).
  The new wallet's address is your account; copy it and share it to
  receive ODC. Wallets are stored only in your own blockchain.json -
  back that file up and never share it (it contains private keys).

Top bar of the dashboard should show "1 peer" when connected to the Mac.
If it shows 0 peers, wait up to a minute (the node retries the seed every
15 seconds). If it still shows 0 peers, run Stop Odicoin.exe, then
Odicoin.exe again. The Mac must be running first.
