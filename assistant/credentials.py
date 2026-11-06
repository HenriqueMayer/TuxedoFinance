# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Stored API keys of one owner (docs/v2/assistant.md).

This module is the only place that turns a plaintext API key into a stored row
and back. It never returns a key to a template, a log or an error message. The
caller holds the key for one request and then drops it. A loaded key is a
``SecretKey`` (``assistant.secret``), so a debug page or a traceback variable
shows a mask; only the adapter reveals it, to build a request header.
"""
import logging

from django.db import transaction
from django.views.decorators.debug import sensitive_variables

from assistant import keys
from assistant.models import ProviderCredential
from assistant.secret import SecretKey, reveal

logger = logging.getLogger('assistant.credentials')


def credential_for(user, provider):
    """Return the credential of one owner and provider, or ``None``."""
    if not getattr(user, 'pk', None) or not provider:
        return None
    return ProviderCredential.objects.filter(owner=user, provider=provider).first()


@sensitive_variables('plaintext')
def save_api_key(user, provider, plaintext):
    """Encrypt ``plaintext`` (a ``SecretKey`` or text) for one owner and provider and store it.

    An existing credential of that provider keeps its row and its id, so the
    runs that refer to it keep their link. The new ciphertext uses the active
    key id. ``KeyFileError`` reaches the caller unchanged, with its code.
    """
    with transaction.atomic():
        credential = (ProviderCredential.objects.select_for_update()
                      .filter(owner=user, provider=provider).first())
        if credential is None:
            credential = ProviderCredential(owner=user, provider=provider)
        key_id, ciphertext = keys.encrypt_secret(
            plaintext, user_id=user.pk, credential_id=credential.pk,
        )
        credential.key_id = key_id
        credential.ciphertext = ciphertext
        # The hint is a slice of the key; it is the only part that is stored as text.
        credential.last_four = reveal(plaintext).strip()[-4:]
        credential.save()
    logger.info('assistant.credentials.saved provider=%s', provider)
    return credential


@sensitive_variables('plaintext')
def load_api_key(credential):
    """Return the key of one stored credential as a ``SecretKey``.

    The owner id, the credential id and the key id of the row must match the
    values that encrypted it. A row that was moved to another owner, or a wrong
    key file, raises ``KeyFileError``, and the user then saves the key again.
    """
    plaintext = keys.decrypt_secret(
        bytes(credential.ciphertext), user_id=credential.owner_id,
        credential_id=credential.pk, key_id=credential.key_id,
    )
    return SecretKey(plaintext)


def remove_credential(user, provider):
    """Delete the credential of one owner and provider.

    Returns whether a row was deleted. Deleting the row deletes the ciphertext;
    the key file stays, because other credentials use it.
    """
    deleted, _ = ProviderCredential.objects.filter(owner=user, provider=provider).delete()
    if deleted:
        logger.info('assistant.credentials.removed provider=%s', provider)
    return bool(deleted)
