# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A wrapper that keeps an API key out of every text form (docs/v2/assistant.md).

The settings form, ``assistant.credentials`` and the runner carry a key as a
``SecretKey``. Its ``repr``, ``str`` and ``format`` show a fixed mask, so a
Django debug page, a log record, a mock call record or a traceback variable
shows the mask instead of the key. Only ``reveal()`` returns the plaintext.
The adapters call it at the last moment, when they build a request header.

The wrapper is not encryption. It protects against accidental output; code
that calls ``reveal()`` still holds the plaintext.
"""

MASK = '********************'


class SecretKey:
    """One API key in memory. Every text form of the object is ``MASK``."""

    __slots__ = ('_value',)

    def __init__(self, value):
        if isinstance(value, SecretKey):
            value = value.reveal()
        if not isinstance(value, str):
            raise TypeError('A secret key holds text.')
        object.__setattr__(self, '_value', value)

    def reveal(self):
        """Return the plaintext. Call it only where a request header is built."""
        return self._value

    def __setattr__(self, name, value):
        raise AttributeError('A secret key cannot change.')

    def __bool__(self):
        return bool(self._value)

    def __len__(self):
        return len(self._value)

    def __repr__(self):
        return f'SecretKey({MASK})'

    def __str__(self):
        return MASK

    def __format__(self, spec):
        return MASK

    # Equality with another wrapper only: a comparison with plain text would
    # make it easy to use the plaintext by mistake.
    def __eq__(self, other):
        if not isinstance(other, SecretKey):
            return NotImplemented
        from django.utils.crypto import constant_time_compare

        return constant_time_compare(self._value, other._value)

    __hash__ = None

    def __reduce__(self):
        # A key never goes into the session, the cache or another pickle store.
        raise TypeError('A secret key cannot be serialized.')

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self


def reveal(value):
    """Return the plaintext of a ``SecretKey`` or of plain text, and '' for anything else."""
    if isinstance(value, SecretKey):
        return value.reveal()
    return value if isinstance(value, str) else ''


def wrap(value):
    """Return ``value`` as a ``SecretKey``; an empty value gives an empty key."""
    if isinstance(value, SecretKey):
        return value
    return SecretKey(value if isinstance(value, str) else '')
