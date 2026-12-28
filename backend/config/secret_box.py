"""Secrets that the application must read again, encrypted with a key of their own.

AES-256-GCM, with a random nonce for each value. The *context* says what the
value is: a value that is moved to another place does not open. The key is a
file outside the data folder (``TUXEDO_KEY_FILE``), so a copy of the database
does not open the secrets. It is created with the first secret.

Each line of the file is ``name:key``. The first line writes; the others only
read, while ``replace_key`` runs.
"""

import base64
import os
import secrets
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings

VERSION = "v1"
NONCE_BYTES = 12


class SecretLost(Exception):
    """The secret does not open: its key is missing, or the value was changed."""


def _path():
    return Path(settings.KEY_FILE)


def _new_line():
    key = base64.urlsafe_b64encode(AESGCM.generate_key(bit_length=256)).decode()
    return f"{secrets.token_hex(4)}:{key}"


def _write(lines, *, replace):
    """Write the file at once and complete, readable by its owner only."""
    path = _path()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    draft = path.with_name(f".{path.name}.{secrets.token_hex(4)}")
    descriptor = os.open(draft, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(descriptor, "w") as file:
            file.write("\n".join(lines) + "\n")
            file.flush()
            os.fsync(file.fileno())
        if replace:
            os.replace(draft, path)
        else:
            try:
                os.link(draft, path)
            except FileExistsError:
                pass  # Another process created it first: that one is the key.
    finally:
        draft.unlink(missing_ok=True)


def _lines():
    try:
        return _path().read_text().split()
    except FileNotFoundError:
        return []


def _keys():
    return [(name, base64.urlsafe_b64decode(key)) for name, _, key in map(_split, _lines())]


def _split(line):
    return line.partition(":")


def seal(text, context):
    """Return ``text`` encrypted. ``context`` is what the value is, and is not secret."""
    if not _lines():
        _write([_new_line()], replace=False)
    name, key = _keys()[0]
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(key).encrypt(nonce, text.encode(), context.encode())
    return f"{VERSION}:{name}:{base64.urlsafe_b64encode(nonce + sealed).decode()}"


def unseal(value, context):
    """Return the text of ``seal``, or raise ``SecretLost``."""
    version, _, rest = value.partition(":")
    name, _, body = rest.partition(":")
    key = dict(_keys()).get(name)
    if version != VERSION or key is None:
        raise SecretLost
    try:
        raw = base64.urlsafe_b64decode(body)
        text = AESGCM(key).decrypt(raw[:NONCE_BYTES], raw[NONCE_BYTES:], context.encode())
    except (InvalidTag, ValueError) as error:
        raise SecretLost from error
    return text.decode()


def add_key():
    """Put a new key in front. The keys of before still read."""
    _write([_new_line(), *_lines()], replace=True)


def drop_old_keys():
    """Keep only the key that writes."""
    _write(_lines()[:1], replace=True)
