"""One action makes one record.

The client gives each form a key and sends it in ``Idempotency-Key``. The
answer of a request that worked is stored with its key, in the transaction
that wrote the records. The same request again, after a second press or an
answer that was lost, gets the stored answer and writes nothing.

SQLite takes the write lock when the transaction starts, so of two equal
requests at the same time the second one waits and then finds the answer.
"""

import hashlib
import re
from datetime import timedelta

from django.db import transaction
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja.utils import check_csrf

HEADER = "Idempotency-Key"
KEY = re.compile(r"[0-9A-Za-z-]{16,64}")
KEPT_FOR = timedelta(days=1)
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _refusal(status, message):
    return JsonResponse({"detail": message, "errors": {"__all__": [message]}}, status=status)


def _digest(request):
    text = f"{request.method} {request.get_full_path()}\n".encode()
    return hashlib.sha256(text + request.body).hexdigest()


def one_action(get_response):
    """Answer a repeated request with a key from the stored answer."""

    def middleware(request):
        key = request.headers.get(HEADER)
        if (
            key is None
            or request.method in SAFE_METHODS
            or not request.path.startswith("/api/")
            or not request.user.is_authenticated
            or check_csrf(request)  # The operation itself refuses it.
        ):
            return get_response(request)
        if not KEY.fullmatch(key):
            return _refusal(400, _("The key of this action is not valid."))
        return _once(request, key, get_response)

    return middleware


def _once(request, key, get_response):
    from accounts.models import SavedAnswer

    answers = SavedAnswer.objects.filter(user=request.user)
    digest = _digest(request)
    with transaction.atomic():
        answers.filter(created_at__lt=timezone.now() - KEPT_FOR).delete()
        saved = answers.filter(key=key).first()
        if saved is not None:
            if saved.request != digest:
                return _refusal(
                    409,
                    _(
                        "This form was already saved, with the values of before. Close it and open the saved record to change it."
                    ),
                )
            return HttpResponse(saved.body, status=saved.status, content_type=saved.content_type)
        response = get_response(request)
        if 200 <= response.status_code < 300:
            SavedAnswer.objects.create(
                user=request.user,
                key=key,
                request=digest,
                status=response.status_code,
                content_type=response.get("Content-Type", ""),
                body=response.content.decode(),
            )
        else:
            transaction.set_rollback(True)
    return response
