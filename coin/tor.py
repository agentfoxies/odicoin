"""Minimal Tor helpers: read the onion hostname, dial .onion via SOCKS5."""

import asyncio
import struct
from pathlib import Path


def read_onion_hostname(hs_dir: str) -> str | None:
    """Read hostname file written by Tor for a hidden service directory."""
    p = Path(hs_dir) / "hostname"
    if not p.exists():
        return None
    return p.read_text().strip()


async def socks5_connect(proxy_host: str, proxy_port: int,
                         dest_host: str, dest_port: int):
    """Open a TCP stream through a SOCKS5 proxy to dest_host:dest_port.

    Returns (reader, writer) just like asyncio.open_connection.
    """
    reader, writer = await asyncio.open_connection(proxy_host, proxy_port, limit=4 * 1024 * 1024)

    # greeting: version 5, 1 method, method 0 (no auth)
    writer.write(b"\x05\x01\x00")
    await writer.drain()
    resp = await reader.readexactly(2)
    if resp != b"\x05\x00":
        writer.close()
        raise OSError(f"SOCKS5 greeting failed: {resp!r}")

    # connect request: version 5, cmd 1 (CONNECT), rsv 0, atyp 3 (domain)
    host_b = dest_host.encode("utf-8")
    if len(host_b) > 255:
        writer.close()
        raise OSError("hostname too long")
    req = b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack("!H", dest_port)
    writer.write(req)
    await writer.drain()

    hdr = await reader.readexactly(4)
    if hdr[0] != 5 or hdr[1] != 0:
        writer.close()
        raise OSError(f"SOCKS5 connect failed: code {hdr[1]}")
    atyp = hdr[3]
    if atyp == 1:
        await reader.readexactly(4)
    elif atyp == 3:
        n = (await reader.readexactly(1))[0]
        await reader.readexactly(n)
    elif atyp == 4:
        await reader.readexactly(16)
    else:
        writer.close()
        raise OSError(f"SOCKS5 bad reply atyp {atyp}")
    await reader.readexactly(2)  # bound port
    return reader, writer
