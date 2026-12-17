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
