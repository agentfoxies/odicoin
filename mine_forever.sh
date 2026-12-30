#!/bin/bash
# Mine through the running node's RPC so the node stays the single writer.
# Usage: ./mine_forever.sh [rpc-host:port]   (default 127.0.0.1:8433)
RPC="${1:-127.0.0.1:8433}"

while true; do
    python3 -m coin mine --rpc "$RPC" || sleep 2
done
