"""Kryptering av appens data med familjekoden (AES-256-GCM, nyckel via PBKDF2-SHA256).

Repot är publikt, så allt som avslöjar signaler eller portfölj krypteras innan det publiceras.
Appen gör samma nyckelhärledning med WebCrypto i webbläsaren.
"""
import base64
import gzip
import json
import os
import unicodedata

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

ITER = 210000


def norm(kod):
    """Samma normalisering som appen: NFC, gemener, bara bokstäver och siffror."""
    return "".join(ch for ch in unicodedata.normalize("NFC", kod).lower() if ch.isalnum())


def nyckel(kod, salt_b64):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=base64.b64decode(salt_b64), iterations=ITER)
    return kdf.derive(norm(kod).encode("utf-8"))


def kryptera(obj, key):
    data = gzip.compress(json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8"), 6)
    iv = os.urandom(12)
    ct = AESGCM(key).encrypt(iv, data, None)
    return dict(v=1, alg="A256GCM+gzip", iv=base64.b64encode(iv).decode(), ct=base64.b64encode(ct).decode())


def dekryptera(blob, key):
    data = AESGCM(key).decrypt(base64.b64decode(blob["iv"]), base64.b64decode(blob["ct"]), None)
    return json.loads(gzip.decompress(data).decode("utf-8"))


def vapid_fran_kod(kod, salt_b64):
    """Notisnyckeln (VAPID, P-256) härledd ur familjekoden, så att bara en hemlighet behövs.
    Returnerar (py_vapid.Vapid01, publik nyckel i base64url för appen)."""
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from py_vapid import Vapid01
    n = 0xFFFFFFFF00000000FFFFFFFFFFFFFFFFBCE6FAADA7179E84F3B9CAC2FC632551  # ordningen för P-256
    hk = HKDF(algorithm=hashes.SHA256(), length=48, salt=base64.b64decode(salt_b64), info=b"mnc-vapid-v1")
    d = int.from_bytes(hk.derive(norm(kod).encode("utf-8")), "big") % (n - 1) + 1
    priv = ec.derive_private_key(d, ec.SECP256R1())
    pub = priv.public_key().public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
    return Vapid01(private_key=priv), base64.urlsafe_b64encode(pub).decode().rstrip("=")
