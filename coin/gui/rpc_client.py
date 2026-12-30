"""Thread-safe RPC client for the desktop GUI."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..rpc import rpc_call, parse_hostport, DEFAULT_RPC_PORT


@dataclass
class RpcConfig:
    host: str = "127.0.0.1"
    port: int = DEFAULT_RPC_PORT
    timeout: int = 10


class RpcClient:
    def __init__(self, host="127.0.0.1", port=DEFAULT_RPC_PORT, timeout=10):
        self.config = RpcConfig(host=host, port=port, timeout=timeout)

    def set_target(self, host: str, port: int):
        self.config.host = host
        self.config.port = int(port)

    @classmethod
    def from_target(cls, target: str, timeout=10):
        host, port = parse_hostport(target, default_port=DEFAULT_RPC_PORT)
        return cls(host=host, port=port, timeout=timeout)

    def call(self, method: str, params: dict | None = None, timeout: int | None = None) -> Any:
        return rpc_call(self.config.host, self.config.port, method, params or {},
                        timeout=timeout or self.config.timeout)

    def getstate(self):
        return self.call("getstate", timeout=8)

    def listwallets(self):
        return self.call("listwallets", timeout=8)

    def createwallet(self, name: str = ""):
        return self.call("createwallet", {"name": name}, timeout=15)

    def send(self, sender: str, recipient: str, amount: int, fee: int = 0):
        return self.call("send", {"sender": sender, "recipient": recipient,
                                  "amount": amount, "fee": fee}, timeout=30)

    def mine(self):
        return self.call("mine", timeout=300)

    def listtransactions(self, address: str | None = None, limit: int = 200):
        params = {"limit": limit}
        if address:
            params["address"] = address
        return self.call("listtransactions", params, timeout=15)

    def getpeers(self):
        return self.call("getpeers", timeout=8)

    def getinfo(self):
        return self.call("getinfo", timeout=8)
