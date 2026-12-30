"""Wallet secret encryption (at rest).

Format: "enc:" + base64(salt(16) || nonce(12) || AES-256-GCM ciphertext+tag)
KDF: PBKDF2-HMAC-SHA256, 600,000 iterations (OWASP 2023).
Cipher: AES-256-GCM.

Plaintext secrets (not starting with "enc:") are treated as legacy unencrypted
values for backwards compatibility.
"""

import base64
import os

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

PBKDF2_ITERATIONS = 600_000
SALT_LEN = 16
NONCE_LEN = 12
KEY_LEN = 32
PREFIX = "enc:"

# Process-local password cache (set by CLI / server startup).
_PASSWORD = None


def set_password(password):
    """Cache the wallet password for this process (or None to clear)."""
    global _PASSWORD
    _PASSWORD = password


def get_password():
    return _PASSWORD


def clear_password():
    set_password(None)


def is_encrypted(value) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)


def _derive_key(password: str, salt: bytes) -> bytes:
    if not isinstance(password, str) or not password:
        raise ValueError("wallet password is required")
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=KEY_LEN,
        salt=salt,
        iterations=PBKDF2_ITERATIONS,
    )
    return kdf.derive(password.encode("utf-8"))


def encrypt_secret(plaintext_hex: str, password: str) -> str:
    """Encrypt a plaintext secret hex string. Returns an 'enc:...' string."""
    if not isinstance(plaintext_hex, str) or not plaintext_hex:
        raise ValueError("secret must be a non-empty string")
    if is_encrypted(plaintext_hex):
        raise ValueError("secret is already encrypted")
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = _derive_key(password, salt)
    ct = AESGCM(key).encrypt(nonce, plaintext_hex.encode("utf-8"), None)
    return PREFIX + base64.b64encode(salt + nonce + ct).decode("ascii")


def decrypt_secret(value: str, password: str = None) -> str:
    """Decrypt an 'enc:...' secret. Plaintext values are returned unchanged."""
    if not is_encrypted(value):
        return value
    if password is None:
        password = _PASSWORD
    if not password:
        raise ValueError(
            "wallet is encrypted — pass --wallet-password-file or run `coin wallet decrypt`")
    raw = base64.b64decode(value[len(PREFIX):])
    if len(raw) < SALT_LEN + NONCE_LEN + 16:
        raise ValueError("encrypted wallet secret is malformed")
    salt = raw[:SALT_LEN]
    nonce = raw[SALT_LEN:SALT_LEN + NONCE_LEN]
    ct = raw[SALT_LEN + NONCE_LEN:]
    key = _derive_key(password, salt)
    try:
        plain = AESGCM(key).decrypt(nonce, ct, None)
    except Exception as e:
        # cryptography raises InvalidTag on wrong password/key.
        raise ValueError("wrong wallet password (or corrupted encrypted secret)") from e
    return plain.decode("utf-8")
