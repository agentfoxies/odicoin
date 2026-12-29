# Odicoin seed nodes

Connect with:

    python3 -m coin serve --peer HOST:PORT

## Tor onion (primary)

- zfqwoqovfj3krfe7vqy7b3kpfiqoeupppg72yxjmukcqi2eg5w4mx4qd.onion:8333

Auto-uses Tor SOCKS5 on 127.0.0.1:9050 when --peer is .onion
(override with --tor-proxy HOST:PORT).

Requires the Tor daemon on the connecting machine:
  macOS:   brew install tor && brew services start tor
  Linux:   sudo apt install tor && sudo systemctl start tor
  Windows: Tor Expert Bundle from torproject.org
