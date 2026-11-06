# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Authenticated encryption of the stored API keys (docs/v2/assistant.md).

The key material is a dedicated file at ``settings.ASSISTANT_KEY_FILE``. A copy
of the database alone therefore cannot decrypt a stored key; a backup of the
whole data directory can, unless the operator moves the file.

File format, JSON with owner-only permissions::

    {"version": 1, "active": "<key id>", "keys": {"<key id>": "<base64 key>"}}

The file keeps the active key id and every earlier key id, so a rotation can
still decrypt the ciphertext of a credential that was not re-encrypted yet.

Each ciphertext is bound to the owner id, the credential id and the key id
through the additional authenticated data (AAD) of AES-GCM. A row that is moved
to another user or to another credential therefore cannot be decrypted.

Every failure raises ``KeyFileError`` with a stable code and never an
underlying exception, a file name or key material.
"""
import base64
import json
import logging
import os
from pathlib import Path
import re
import stat

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from django.conf import settings
from django.views.decorators.debug import sensitive_variables

from assistant.secret import reveal

logger = logging.getLogger('assistant.keys')

FORMAT_VERSION = 1
# One byte of envelope version, then the nonce, then the AES-GCM output with
# its 16-byte tag. The version byte allows a later format without a guess.
ENVELOPE_VERSION = 1
KEY_BITS = 256
NONCE_BYTES = 12
TAG_BYTES = 16
MAX_SECRET_CHARS = 512
MAX_KEY_FILE_BYTES = 64 * 1024
MAX_CIPHERTEXT_BYTES = 4096
_KEY_ID = re.compile(r'\A[0-9a-f]{32}\Z')
_AAD_PREFIX = b'tuxedo-assistant-credential:v1'
# A stored API key is printable text without space. The check refuses a value
# that could carry a header break into a provider request.
_SECRET = re.compile(r'\A[\x21-\x7e]{8,}\Z')
# A marker and everything after it on that line. A scheme word such as
# "Bearer" sits between the header name and the value, so a pattern that eats
# only the next word would leave the key in the text.
_REDACT = re.compile(r'(?i)\b(bearer|x-api-key|authorization|api[-_]?key)\b[^\r\n]*')


class KeyFileError(RuntimeError):
    """A stable diagnostic code, never an exception text or key material."""

    def __init__(self, code='key_error'):
        self.code = code
        super().__init__(code)


def redact(text):
    """Return ``text`` with credential-carrying values replaced.

    Log messages use fixed codes. This helper is the second barrier for a text
    that a caller did not build itself, for example a header dump.
    """
    if not isinstance(text, str):
        return ''
    return _REDACT.sub(lambda match: f'{match.group(1)} [redacted]', text)


def key_file_path():
    """Return the configured key file path."""
    return Path(settings.ASSISTANT_KEY_FILE)


def active_key_id():
    """Return the active key id of the existing key file.

    It fails closed: a missing file raises ``KeyFileError('key_missing')``.
    Only ``encrypt_secret`` creates the file, so reading never writes.
    """
    return _read_key_file()['active']


@sensitive_variables('plaintext', 'secret')
def encrypt_secret(plaintext, *, user_id, credential_id):
    """Return ``(key_id, ciphertext)`` for one credential of one owner.

    The key file is created when it does not exist, because the first saved key
    needs one and no ciphertext can depend on an earlier key at that moment.
    """
    secret = validate_secret(plaintext)
    document = _read_key_file(create=True)
    key_id = document['active']
    nonce = os.urandom(NONCE_BYTES)
    sealed = AESGCM(document['keys'][key_id]).encrypt(
        nonce, secret.encode('utf-8'), _aad(user_id, credential_id, key_id)
    )
    return key_id, bytes([ENVELOPE_VERSION]) + nonce + sealed


@sensitive_variables('plaintext')
def decrypt_secret(ciphertext, *, user_id, credential_id, key_id):
    """Return the plaintext of one credential of one owner.

    Codes: ``key_missing`` and ``key_invalid`` for the file, ``key_unknown``
    when the file has no such key id, and ``decrypt_failed`` when the
    ciphertext, the owner, the credential or the key does not match.
    """
    identifier = _validate_key_id(key_id)
    document = _read_key_file()
    key = document['keys'].get(identifier)
    if key is None:
        raise KeyFileError('key_unknown')
    raw = bytes(ciphertext or b'')
    if (len(raw) < 1 + NONCE_BYTES + TAG_BYTES or len(raw) > MAX_CIPHERTEXT_BYTES
            or raw[0] != ENVELOPE_VERSION):
        raise KeyFileError('decrypt_failed')
    try:
        plaintext = AESGCM(key).decrypt(
            raw[1:1 + NONCE_BYTES], raw[1 + NONCE_BYTES:],
            _aad(user_id, credential_id, identifier),
        )
        return plaintext.decode('utf-8')
    except (InvalidTag, UnicodeDecodeError, ValueError):
        raise KeyFileError('decrypt_failed') from None


def add_key():
    """Add a new active key to the file and return its id.

    Every earlier key id stays in the file, so ciphertext that was not
    re-encrypted yet still decrypts. ``rotate_assistant_key`` calls this.
    """
    document = _read_key_file(create=True)
    identifier = os.urandom(16).hex()
    if identifier in document['keys']:  # pragma: no cover - 128 random bits
        raise KeyFileError('key_invalid')
    document['keys'][identifier] = AESGCM.generate_key(KEY_BITS)
    document['active'] = identifier
    _write_key_file(document, replace=True)
    logger.info('assistant.keys.rotated')
    return identifier


def known_key_ids():
    """Return every key id of the file, with the active one first."""
    document = _read_key_file()
    others = sorted(key for key in document['keys'] if key != document['active'])
    return (document['active'], *others)


def _aad(user_id, credential_id, key_id):
    """Return the additional authenticated data of one ciphertext.

    The three identifiers are part of the authentication tag. A row that is
    copied to another user or credential, or a key id that is changed in the
    database, therefore fails to decrypt instead of returning a key.
    """
    parts = (_AAD_PREFIX, str(user_id).encode('utf-8'),
             str(credential_id).encode('utf-8'), str(key_id).encode('utf-8'))
    for part in parts[1:]:
        if not part or b'|' in part:
            raise KeyFileError('binding_invalid')
    return b'|'.join(parts)


@sensitive_variables('plaintext', 'secret')
def validate_secret(plaintext):
    """Return the stripped key, or raise ``KeyFileError('secret_invalid')``.

    A stored key is printable text without space, so it cannot carry a header
    break into a provider request. The caller never logs the value.
    """
    # A SecretKey or plain text; any other type gives '' and is refused below.
    secret = reveal(plaintext).strip()
    if len(secret) > MAX_SECRET_CHARS or not _SECRET.fullmatch(secret):
        raise KeyFileError('secret_invalid')
    return secret


def _validate_key_id(key_id):
    if not isinstance(key_id, str) or not _KEY_ID.fullmatch(key_id):
        raise KeyFileError('key_unknown')
    return key_id


def _read_key_file(*, create=False):
    """Return ``{'active': str, 'keys': {id: bytes}}`` of the key file.

    ``create`` writes a new file with one key when none exists. An existing
    file is never replaced by a new one: ``_write_key_file`` uses O_EXCL, so a
    concurrent creation keeps the file that arrived first and this call then
    reads it.
    """
    path = key_file_path()
    try:
        raw = _read_private_file(path)
    except FileNotFoundError:
        if not create:
            raise KeyFileError('key_missing') from None
        document = {'active': os.urandom(16).hex()}
        document['keys'] = {document['active']: AESGCM.generate_key(KEY_BITS)}
        try:
            _write_key_file(document, replace=False)
        except FileExistsError:
            return _read_key_file()
        logger.info('assistant.keys.created')
        return document
    except OSError:
        raise KeyFileError('storage_error') from None
    return _parse_key_file(raw)


def _read_private_file(path):
    """Return the bytes of a regular owner-only file without following a link."""
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    descriptor = os.open(path, flags)
    try:
        info = os.fstat(descriptor)
        _check_private(info)
        if info.st_size > MAX_KEY_FILE_BYTES:
            raise KeyFileError('key_invalid')
        return os.read(descriptor, MAX_KEY_FILE_BYTES)
    finally:
        os.close(descriptor)


def _check_private(info):
    """Refuse a key file that is not a private regular file of this account."""
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise KeyFileError('key_invalid')
    if os.name == 'posix':
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise KeyFileError('key_permissions')


def _parse_key_file(raw):
    try:
        document = json.loads(raw.decode('utf-8'))
        if (not isinstance(document, dict) or document.get('version') != FORMAT_VERSION
                or not isinstance(document.get('keys'), dict)
                or not _KEY_ID.fullmatch(str(document.get('active')))
                or document['active'] not in document['keys']):
            raise KeyFileError('key_invalid')
        keys = {}
        for identifier, value in document['keys'].items():
            if not _KEY_ID.fullmatch(str(identifier)):
                raise KeyFileError('key_invalid')
            key = base64.b64decode(str(value), validate=True)
            if len(key) != KEY_BITS // 8:
                raise KeyFileError('key_invalid')
            keys[identifier] = key
    except (UnicodeDecodeError, ValueError, TypeError):
        raise KeyFileError('key_invalid') from None
    return {'active': document['active'], 'keys': keys}


def _write_key_file(document, *, replace):
    """Write the key file with owner-only permissions.

    ``replace=False`` creates the file and never overwrites an existing one
    (O_EXCL). ``replace=True`` is the rotation path: it writes a private
    temporary file in the same directory and renames it, so a reader sees
    either the old or the complete new file. An explicit ``umask`` keeps the
    mode owner-only even when the process umask is permissive.
    """
    path = key_file_path()
    payload = json.dumps({
        'version': FORMAT_VERSION,
        'active': document['active'],
        'keys': {identifier: base64.b64encode(key).decode('ascii')
                 for identifier, key in document['keys'].items()},
    }, separators=(',', ':')).encode('utf-8')
    target = path.with_name(f'{path.name}.new-{os.urandom(8).hex()}') if replace else path
    previous = os.umask(0o077)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                             | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            os.write(descriptor, payload)
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        if replace:
            os.replace(target, path)
    except FileExistsError:
        raise
    except OSError:
        raise KeyFileError('storage_error') from None
    finally:
        os.umask(previous)
        if replace and Path(target).exists():
            try:
                os.unlink(target)
            except OSError:
                pass
