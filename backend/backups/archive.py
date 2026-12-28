"""The format of a backup file, and the code that opens it.

The code is the only thing that opens a backup. The installation keeps the
*public* half of it, so it makes backups by itself and cannot open them. The
encryption is HPKE (RFC 9180) of the library ``cryptography``: X25519,
HKDF-SHA256 and AES-256-GCM.

A file is: ``MAGIC``, the public key, and the encrypted database, compressed.
"""

import base64
import hashlib
import secrets
import sqlite3
import zlib

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

MAGIC = b"TUXEDO-BACKUP-1\n"
KEY_BYTES = 32
SUITE = Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)

SECRET_BYTES = 16
CHECK_BYTES = 4


class WrongCode(Exception):
    """The text is not a code: a character is wrong or missing."""


class NotABackup(Exception):
    """The file is not a backup, was changed, or belongs to another code."""


def _check(secret):
    return hashlib.sha256(b"tuxedo backup code" + secret).digest()[:CHECK_BYTES]


def new_code():
    """Return a new code: 128 random bits and a check, in groups of four characters."""
    secret = secrets.token_bytes(SECRET_BYTES)
    text = base64.b32encode(secret + _check(secret)).decode()
    return "-".join(text[start : start + 4] for start in range(0, len(text), 4))


def private_key(code):
    """Return the key of a typed code. Spaces, dashes and small letters do not matter."""
    text = "".join(code.split()).replace("-", "").upper()
    try:
        raw = base64.b32decode(text)
    except ValueError as error:
        raise WrongCode from error
    secret, check = raw[:SECRET_BYTES], raw[SECRET_BYTES:]
    if not secrets.compare_digest(check, _check(secret)):
        raise WrongCode
    seed = HKDF(SHA256(), KEY_BYTES, salt=None, info=b"tuxedo backup key").derive(secret)
    return X25519PrivateKey.from_private_bytes(seed)


def public_key(code):
    """Return the half of the code that makes backups, as bytes."""
    return private_key(code).public_key().public_bytes_raw()


def pack(database, public):
    """Return the backup file of ``database`` (bytes) for the holder of the code."""
    header = MAGIC + public
    return header + SUITE.encrypt(
        zlib.compress(database), X25519PublicKey.from_public_bytes(public), info=header
    )


def unpack(content, code):
    """Return the database of a backup file. Nothing of a changed file is returned."""
    header = content[: len(MAGIC) + KEY_BYTES]
    if not header.startswith(MAGIC) or len(header) < len(MAGIC) + KEY_BYTES:
        raise NotABackup("This file is not a backup of Tuxedo Finance.")
    key = private_key(code)
    if key.public_key().public_bytes_raw() != header[len(MAGIC) :]:
        raise NotABackup("This backup was made with another code.")
    try:
        return zlib.decompress(SUITE.decrypt(content[len(header) :], key, info=header))
    except (InvalidTag, zlib.error) as error:
        raise NotABackup("This backup is damaged. Use another one.") from error


def in_memory(database):
    """Open the bytes of a database without writing them to the disk."""
    # Bytes 18 and 19 say "WAL", which a database in memory cannot have.
    connection = sqlite3.connect(":memory:")
    connection.deserialize(database[:18] + b"\x01\x01" + database[20:])
    return connection
