"""The record of what happened to the access of a user: sign-ins, new passwords, the second factor."""

from allauth.account.adapter import get_adapter
from allauth.account.signals import password_changed, user_logged_in
from allauth.mfa.signals import (
    authentication_failed,
    authenticator_added,
    authenticator_removed,
    authenticator_reset,
)
from django.contrib.auth import get_user_model
from django.contrib.auth.signals import user_login_failed
from django.contrib.sessions.models import Session
from django.utils import timezone

from accounts.models import SecurityEvent

KEPT = 200
Kind = SecurityEvent.Kind


def record(user, kind, request=None):
    """Write one event of ``user``, and forget the ones after the latest ``KEPT``."""
    SecurityEvent.objects.create(
        user=user,
        kind=kind,
        ip=get_adapter().get_client_ip(request) if request else None,
        user_agent=request.headers.get("User-Agent", "")[:200] if request else "",
    )
    old = SecurityEvent.objects.filter(user=user).values_list("pk", flat=True)[KEPT:]
    SecurityEvent.objects.filter(pk__in=list(old)).delete()


def _signed_in(request, user, **kwargs):
    Session.objects.filter(expire_date__lt=timezone.now()).delete()
    record(user, Kind.SIGN_IN, request)


def _wrong_password(credentials, request=None, **kwargs):
    # Only for a user that exists: a wrong name is not kept, it can be a password.
    user = get_user_model().objects.filter(username=credentials.get("username", "")).first()
    if user:
        record(user, Kind.WRONG_PASSWORD, request)


def _wrong_code(request, user, **kwargs):
    record(user, Kind.WRONG_CODE, request)


def _new_password(request, user, **kwargs):
    record(user, Kind.NEW_PASSWORD, request)


def _factor_added(request, user, authenticator, **kwargs):
    if authenticator.type == authenticator.Type.TOTP:
        record(user, Kind.SECOND_FACTOR_ON, request)


def _factor_removed(request, user, authenticator, **kwargs):
    if authenticator.type == authenticator.Type.TOTP:
        record(user, Kind.SECOND_FACTOR_OFF, request)


def _new_codes(request, user, **kwargs):
    record(user, Kind.NEW_CODES, request)


def connect():
    for signal, receiver in (
        (user_logged_in, _signed_in),
        (user_login_failed, _wrong_password),
        (authentication_failed, _wrong_code),
        (password_changed, _new_password),
        (authenticator_added, _factor_added),
        (authenticator_removed, _factor_removed),
        (authenticator_reset, _new_codes),
    ):
        signal.connect(receiver, dispatch_uid=f"accounts-events-{receiver.__name__}")
