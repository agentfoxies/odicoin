"""Simplified HD address derivation for Odicoin (BIP32-inspired).

Derive child addresses from a master PUBLIC key (xpub) without the private
key. The merchant keeps the master secret (xprv); the POS runs with xpub
only.

Derivation (non-hardened, no chain codes):
  I          = SHA256(parent_pubkey_64b || index_u32_be)
  child_priv = (parent_priv + I) mod n
  child_pub  = parent_pub + I*G

Public derivation works because child_pub = parent_pub + I*G depends only
on parent_pub and I (both public). Private derivation uses parent_priv to
compute the same child_priv whose public key matches child_pub.
"""

from hashlib import sha256

from ecdsa import SECP256k1, SigningKey, VerifyingKey
from ecdsa.ellipticcurve import Point, INFINITY

from .crypto import address_from_pubkey

_CURVE = SECP256k1
_N = _CURVE.order


def _derive_scalar(parent_pub_bytes: bytes, index: int) -> int:
    if index < 0 or index >= 2**32:
        raise ValueError("index must be in [0, 2^32)")
    digest = sha256(parent_pub_bytes + index.to_bytes(4, "big")).digest()
    return int.from_bytes(digest, "big")


def derive_child_private(master_secret_hex: str, index: int) -> str:
    """Derive child private key hex from master private key + index."""
    parent_sk = SigningKey.from_string(bytes.fromhex(master_secret_hex), curve=_CURVE)
    parent_pub = parent_sk.get_verifying_key().to_string()  # 64 bytes (x||y)
    I = _derive_scalar(parent_pub, index)
    parent_int = int(master_secret_hex, 16)
    child_int = (parent_int + I) % _N
    if child_int == 0:
        raise ValueError("derived private key is zero")
    return child_int.to_bytes(32, "big").hex()


def derive_child_public(master_pubkey_hex: str, index: int) -> str:
    """Derive child public key hex (64 bytes x||y) from master pubkey + index."""
    parent_pub = bytes.fromhex(master_pubkey_hex)
    if len(parent_pub) != 64:
        raise ValueError("master pubkey must be 64 bytes (x||y)")
    I = _derive_scalar(parent_pub, index)
    x = int.from_bytes(parent_pub[:32], "big")
    y = int.from_bytes(parent_pub[32:], "big")
    parent_point = Point(_CURVE.curve, x, y, _N)
    I_G = I * _CURVE.generator
    child_point = parent_point + I_G
    if child_point == INFINITY:
        raise ValueError("derived point at infinity")
    child_bytes = child_point.x().to_bytes(32, "big") + child_point.y().to_bytes(32, "big")
    return child_bytes.hex()


def derive_child_address(master_pubkey_hex: str, index: int) -> str:
    """Derive child address (odc_...) from master pubkey + index."""
    return address_from_pubkey(derive_child_public(master_pubkey_hex, index))
