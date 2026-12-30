"""Encrypted P2P transport (BIP324-inspired, minimal).

Handshake:
  initiator -> enc_hello {pubkey}        (plaintext JSON line)
  responder -> enc_hello_ack {pubkey}    (plaintext JSON line)
  both derive X25519 shared secret -> HKDF-SHA256 per-direction keys

After handshake, every message is framed as:
  4-byte big-endian payload length || 12-byte nonce || ChaCha20-Poly1305 ciphertext+tag

Nonce is a per-direction incrementing counter (never reused with the same key).
Direction keys:
  k_i2r = HKDF(shared, info="odicoin-p2p-i2r", len=32)  initiator -> responder
  k_r2i = HKDF(shared, info="odicoin-p2p-r2i", len=32)  responder -> initiator
"""

import os
import struct

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import ChaCha20Poly1305
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

NONCE_LEN = 12
TAG_LEN = 16
LEN_PREFIX = 4
MAX_PLAINTEXT = 4 * 1024 * 1024


def generate_ephemeral():
    """Return (private_key_obj, public_bytes_32)."""
    priv = X25519PrivateKey.generate()
    pub = priv.public_key().public_bytes(
        encoding=serialization.Encoding.Raw,
        format=serialization.PublicFormat.Raw,
    )
    return priv, pub


def derive_shared(priv, peer_pub_bytes: bytes) -> bytes:
    peer_pub = X25519PublicKey.from_public_bytes(peer_pub_bytes)
    return priv.exchange(peer_pub)


def derive_keys(shared: bytes):
    """Return (k_i2r, k_r2i) as 32-byte keys."""
    def _hkdf(info):
        return HKDF(algorithm=hashes.SHA256(), length=32, salt=None, info=info).derive(shared)
    return _hkdf(b"odicoin-p2p-i2r"), _hkdf(b"odicoin-p2p-r2i")


def _nonce(counter: int) -> bytes:
    if counter < 0 or counter >= (1 << 96):
        raise ValueError("nonce counter overflow")
    return counter.to_bytes(NONCE_LEN, "big")


def encrypt_frame(key: bytes, counter: int, msg_bytes: bytes) -> bytes:
    """Encrypt a message into a framed bytes object."""
    if not isinstance(msg_bytes, (bytes, bytearray)):
        msg_bytes = bytes(msg_bytes)
    if len(msg_bytes) > MAX_PLAINTEXT:
        raise ValueError("message too large to encrypt")
    nonce = _nonce(counter)
    ct = ChaCha20Poly1305(key).encrypt(nonce, bytes(msg_bytes), None)
    payload_len = NONCE_LEN + len(ct)
    return struct.pack("!I", payload_len) + nonce + ct


async def read_encrypted_frame(reader, key: bytes, counter: int) -> bytes:
    """Read and decrypt one framed message from an asyncio StreamReader."""
    header = await reader.readexactly(LEN_PREFIX)
    (payload_len,) = struct.unpack("!I", header)
    if payload_len < NONCE_LEN + TAG_LEN or payload_len > NONCE_LEN + TAG_LEN + MAX_PLAINTEXT:
        raise ValueError("invalid encrypted frame length: %d" % payload_len)
    payload = await reader.readexactly(payload_len)
    nonce = payload[:NONCE_LEN]
    ct = payload[NONCE_LEN:]
    # Enforce expected counter to prevent replay/reorder on this ordered stream.
    expected = _nonce(counter)
    if nonce != expected:
        raise ValueError("unexpected nonce (replay or reorder)")
    return ChaCha20Poly1305(key).decrypt(nonce, ct, None)
