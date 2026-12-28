"""The JSON API: one ``NinjaAPI`` that mounts one router per application.

Every operation needs the Django session unless it sets ``auth=None``. Cookie
authentication also checks the CSRF token on unsafe methods. Signing in and
signing up are operations of django-allauth (``accounts.urls``).
"""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.utils.translation import gettext as _
from ninja import NinjaAPI
from ninja.errors import HttpError
from ninja.errors import ValidationError as RequestValidationError
from ninja.security import SessionAuth

from accounts import access
from config import __version__
from config.http import StrictParser
from config.versions import OldVersion


class CompleteSignIn(SessionAuth):
    """The session, of a user who has the second factor when the installation requires it.

    The few operations that a user needs before that have ``auth=django_auth``.
    """

    def authenticate(self, request, key):
        user = super().authenticate(request, key)
        if user and access.second_factor_missing(user):
            raise HttpError(403, _("Turn on the second factor first."))
        return user


api = NinjaAPI(
    title="Tuxedo Finance",
    version=__version__,
    auth=CompleteSignIn(),
    docs_url=None,
    parser=StrictParser(),
)


@api.exception_handler(DjangoValidationError)
def domain_validation_error(request, error):
    """Return a domain validation failure as field errors.

    Domain services raise Django's ``ValidationError``. Errors without a field
    use the key ``__all__``.
    """
    if hasattr(error, "error_dict"):
        errors = {
            field: [str(m) for m in messages] for field, messages in error.message_dict.items()
        }
    else:
        errors = {"__all__": [str(m) for m in error.messages]}
    return api.create_response(request, {"detail": "Invalid data", "errors": errors}, status=400)


def plain_message(item):
    """Say in the language of the request what is wrong with one value.

    The text of the schema library is technical and only in English.
    """
    kind = item.get("type", "")
    if kind in {"less_than_equal", "less_than"}:
        return _("This value is larger than the application accepts.")
    if kind in {"greater_than_equal", "greater_than"}:
        return _("This value is smaller than the application accepts.")
    if kind == "string_too_long":
        return _("This text is too long.")
    if kind in {"missing", "string_too_short"}:
        return _("This field is required.")
    if kind == "value_error" and "error" in item.get("ctx", {}):
        return str(item["ctx"]["error"])
    return _("This value is not valid.")


@api.exception_handler(RequestValidationError)
def request_validation_error(request, error):
    """Return a malformed request in the same shape as a domain failure."""
    errors = {}
    for item in error.errors:
        location = [
            str(part) for part in item.get("loc", []) if part not in {"body", "payload", "data"}
        ]
        errors.setdefault(".".join(location) or "__all__", []).append(plain_message(item))
    return api.create_response(request, {"detail": "Invalid request", "errors": errors}, status=422)


@api.exception_handler(OldVersion)
def old_version(request, error):
    """Refuse a change of an old copy of a record (``config.versions``)."""
    message = _(
        "This record changed in another window or on another device. Close this form and open it again."
    )
    body = {"detail": message, "errors": {"__all__": [message]}}
    return api.create_response(request, body, status=409)


@api.get("/health", auth=None, tags=["system"], summary="Report that the server answers")
def health(request):
    return {"status": "ok", "version": __version__}


api.add_router("/session", "accounts.api.router", tags=["session"])
api.add_router("/backups", "backups.api.router", tags=["backups"])
api.add_router("/banking", "banking.api.router", tags=["banking"])
api.add_router("/connections", "connections.api.router", tags=["connections"])
api.add_router("/ledger", "ledger.api.router", tags=["ledger"])
api.add_router("/imports", "ledger.import_api.router", tags=["imports"])
api.add_router("/incomes", "ledger.income_api.router", tags=["incomes"])
api.add_router("/investments", "investments.api.router", tags=["investments"])
api.add_router("/plan", "planning.api.router", tags=["plan"])
api.add_router("/reports", "reports.api.router", tags=["reports"])
