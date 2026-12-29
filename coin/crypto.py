# pip install ecdsa
import hashlib
from ecdsa import SigningKey, VerifyingKey, SECP256k1

def sha256(b: bytes) -> bytes: return hashlib.sha256(b).digest()
def hash256(b: bytes) -> bytes: return sha256(sha256(b))
def hash160(b: bytes) -> bytes:
    return hashlib.new('ripemd160', sha256(b)).digest()

B58 = '123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz'

def b58encode(b: bytes) -> str:
    n = int.from_bytes(b, 'big'); out = ''
    while n: n, r = divmod(n, 58); out = B58[r] + out
    return '1' * (len(b) - len(b.lstrip(b'\x00'))) + out

def b58decode(s: str) -> bytes:
    n = 0
    for c in s: n = n * 58 + B58.index(c)
    pad = len(s) - len(s.lstrip('1'))
    return b'\x00' * pad + n.to_bytes((n.bit_length() + 7) // 8, 'big')

class KeyPair:
    def __init__(self, sk):
        self.sk = sk
        self.pk = sk.get_verifying_key()

    @classmethod
    def generate(cls):
        return cls(SigningKey.generate(curve=SECP256k1))

    @classmethod
    def from_secret(cls, secret_hex: str):
        return cls(SigningKey.from_string(bytes.fromhex(secret_hex), curve=SECP256k1))

    def secret_hex(self) -> str:
        return self.sk.to_string().hex()

    def pubkey_hex(self) -> str:
        return self.pk.to_string().hex()          # 64 bytes, x||y

    def sign(self, data: bytes) -> str:
        return self.sk.sign_deterministic(data, hashfunc=hashlib.sha256).hex()

    def address(self, version=b'\x4f') -> str:    # 0x4f = "O" for Odicoin
        payload = version + hash160(bytes.fromhex(self.pubkey_hex()))
        return 'odc_' + b58encode(payload + hash256(payload)[:4])

def address_from_pubkey(pubkey_hex: str, version=b'\x4f') -> str:
    payload = version + hash160(bytes.fromhex(pubkey_hex))
    return 'odc_' + b58encode(payload + hash256(payload)[:4])

def verify(pubkey_hex: str, data: bytes, sig_hex: str) -> bool:
    try:
        vk = VerifyingKey.from_string(
            bytes.fromhex(pubkey_hex), curve=SECP256k1
        )
        sig = bytes.fromhex(sig_hex)
        digest = hashlib.sha256(data).digest()
        return vk.verify_digest(sig, digest)
    except Exception:
        return False
