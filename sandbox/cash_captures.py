# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owner-bound references to captured cash-plan sources.

Forms submit a small signed reference instead of the complete snapshot. Each
reference names a short-lived ``CashCapture`` row owned by the same user.
Saved drafts keep their own snapshot copy; opening one stores an equivalent
capture so another tab's later save cannot invalidate the open form.
"""
from datetime import timedelta
import hashlib
from uuid import UUID, uuid4

from django.core import signing
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext as _

from sandbox.models import CashCapture

SALT = 'planning.cash-flow.capture.v2'
RETAIN_PER_USER = 30
RETAIN_DAYS = 7


def _identity(snapshot):
    # The fingerprint excludes the capture time. Two captures with equal
    # sources but different times remain distinct evidence.
    raw = f"{snapshot.get('fingerprint', '')}:{snapshot.get('captured_at', '')}"
    return hashlib.sha256(raw.encode()).hexdigest()


def store_capture(user, snapshot):
    """Persist or reuse one capture and prune old captures of the same owner."""
    identity = _identity(snapshot)
    capture = CashCapture.objects.filter(user=user, identity=identity).first()
    if capture is None:
        capture = CashCapture.objects.create(user=user, key=uuid4(), identity=identity, payload=snapshot)
    else:
        # Reuse keeps the open reference alive for the retention window.
        CashCapture.objects.filter(pk=capture.pk).update(created_at=timezone.now())
    CashCapture.objects.filter(user=user, created_at__lt=timezone.now() - timedelta(days=RETAIN_DAYS)).delete()
    surplus = list(CashCapture.objects.filter(user=user).values_list('pk', flat=True)[RETAIN_PER_USER:])
    if surplus:
        CashCapture.objects.filter(user=user, pk__in=surplus).delete()
    return signing.dumps({'owner': user.pk, 'capture': str(capture.key)}, salt=SALT)


def load_capture(token, user):
    """Return the referenced snapshot, or reject a foreign, expired or tampered reference."""
    try:
        data = signing.loads(token, salt=SALT)
        if not isinstance(data, dict) or data.get('owner') != user.pk:
            raise ValueError
        capture = CashCapture.objects.filter(user=user, key=UUID(str(data['capture']))).first()
    except (signing.BadSignature, KeyError, TypeError, ValueError):
        raise ValidationError(_('This captured source is invalid for your account. Reopen the plan.')) from None
    if capture is None:
        raise ValidationError(_('This captured source has expired. Reopen the plan or update its sources.'))
    snapshot = capture.payload
    if not isinstance(snapshot, dict) or snapshot.get('user_id') != user.pk or snapshot.get('schema_version') != 1:
        raise ValidationError(_('This captured source is invalid for your account. Reopen the plan.'))
    return snapshot
