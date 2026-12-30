#!/bin/bash
# Odicoin launcher for macOS.
#
# Double-click Odicoin: starts Tor (if needed), the node and the web
# dashboard in the background, then opens the dashboard in the browser.
# A copy of this script named *Stop* stops the node and dashboard instead.
#
# Optional environment overrides (mainly for testing):
#   ODICOIN_HOME, ODICOIN_PYTHON, ODICOIN_NODE_PORT, ODICOIN_RPC_PORT,
#   ODICOIN_WEB_PORT, ODICOIN_TOR_PORT, ODICOIN_TOR_DIR, ODICOIN_NO_BROWSER=1
set -u

export PATH="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${PATH:-}"

NODE_PORT="${ODICOIN_NODE_PORT:-8333}"
RPC_PORT="${ODICOIN_RPC_PORT:-8433}"
WEB_PORT="${ODICOIN_WEB_PORT:-8080}"
TOR_PORT="${ODICOIN_TOR_PORT:-9050}"
TOR_DIR="${ODICOIN_TOR_DIR:-/opt/homebrew/var/tor/odicoin}"

MODE=start
case "$(basename "$0" | tr '[:upper:]' '[:lower:]')" in
    *stop*) MODE=stop ;;
esac
[ "${1:-}" = "stop" ] && MODE=stop

alert() {
    /usr/bin/osascript -e 'on run argv' \
        -e 'display alert "Odicoin" message (item 1 of argv) as critical' \
        -e 'end run' "$1" >/dev/null 2>&1 || true
}

note() {
    /usr/bin/osascript -e 'on run argv' \
        -e 'display notification (item 1 of argv) with title "Odicoin"' \
        -e 'end run' "$1" >/dev/null 2>&1 || true
}

listening() {
    /usr/bin/nc -z -G 1 127.0.0.1 "$1" >/dev/null 2>&1
}

repo_ok() {
    [ -n "$1" ] && [ -f "$1/coin/cli.py" ] && [ -f "$1/config.json" ]
}

find_repo() {
    local d
    for d in "${ODICOIN_HOME:-}" "$HOME/crypto-coin" "/Users/malek/crypto-coin"; do
        if repo_ok "$d"; then printf '%s\n' "$d"; return 0; fi
    done
    # App placed directly inside the repo: <repo>/Odicoin.app/Contents/MacOS/Odicoin
    d="$(cd "$(dirname "$0")/../../.." 2>/dev/null && pwd || true)"
    if repo_ok "$d"; then printf '%s\n' "$d"; return 0; fi
    return 1
}

find_python() {
    local p
    for p in "${ODICOIN_PYTHON:-}" \
             /usr/local/bin/python3 \
             /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
             /Library/Frameworks/Python.framework/Versions/3.14/bin/python3 \
             /opt/homebrew/bin/python3 \
             "$(command -v python3 2>/dev/null || true)"; do
        if [ -n "$p" ] && [ -x "$p" ] && "$p" -c "import ecdsa" >/dev/null 2>&1; then
            printf '%s\n' "$p"
            return 0
        fi
    done
    return 1
}

REPO="$(find_repo)" || {
    alert "Could not find the Odicoin folder (expected ~/crypto-coin with coin/cli.py)."
    exit 1
}
RUN="$REPO/.run"

if [ "$MODE" = stop ]; then
    pkill -f "coin serve --port $NODE_PORT" 2>/dev/null || true
    pkill -f "coin web --port $WEB_PORT" 2>/dev/null || true
    pkill -f "coin pos --port $WEB_PORT" 2>/dev/null || true
    note "Node and dashboard stopped."
    exit 0
fi

mkdir -p "$RUN"
PY="$(find_python)" || {
    alert "Python 3 with the 'ecdsa' package was not found. Run: python3 -m pip install ecdsa"
    exit 1
}
cd "$REPO" || exit 1

TOR_WARN=""
if ! listening "$TOR_PORT"; then
    if [ -x /opt/homebrew/bin/brew ] && [ "$TOR_PORT" = "9050" ]; then
        /opt/homebrew/bin/brew services start tor >>"$RUN/tor.log" 2>&1 || true
    fi
    for _ in $(seq 1 20); do listening "$TOR_PORT" && break; sleep 1; done
    if ! listening "$TOR_PORT"; then
        TOR_WARN="The dashboard started, but Tor is not running on 127.0.0.1:${TOR_PORT}, so other computers cannot connect to this Mac. Start Tor (brew services start tor) and run Odicoin again."
    fi
fi

if ! listening "$RPC_PORT"; then
    nohup "$PY" -m coin serve --port "$NODE_PORT" --rpc-port "$RPC_PORT" \
        --tor "$TOR_DIR" >>"$RUN/node.log" 2>&1 </dev/null &
    echo $! >"$RUN/node.pid"
    for _ in $(seq 1 90); do listening "$RPC_PORT" && break; sleep 1; done
    if ! listening "$RPC_PORT"; then
        alert "The Odicoin node did not start. See $RUN/node.log"
        exit 1
    fi
fi

if ! listening "$WEB_PORT"; then
    nohup "$PY" -m coin web --port "$WEB_PORT" --rpc "127.0.0.1:$RPC_PORT" \
        >>"$RUN/web.log" 2>&1 </dev/null &
    echo $! >"$RUN/web.pid"
    for _ in $(seq 1 90); do listening "$WEB_PORT" && break; sleep 1; done
    if ! listening "$WEB_PORT"; then
        alert "The Odicoin dashboard did not start. See $RUN/web.log"
        exit 1
    fi
fi

if [ "${ODICOIN_NO_BROWSER:-}" != "1" ]; then
    /usr/bin/open "http://127.0.0.1:$WEB_PORT/"
fi
[ -n "$TOR_WARN" ] && alert "$TOR_WARN"
exit 0
