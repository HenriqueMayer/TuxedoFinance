"""The open sessions of a user, the state of the second factor and the latest events."""

from datetime import timedelta

from allauth.account.internal.flows.reauthentication import did_recently_reauthenticate
from allauth.mfa.models import Authenticator
from allauth.usersessions.models import UserSession
from django.conf import settings
from django.core.exceptions import ValidationError
from django.http import Http404
from django.utils import timezone
from django.utils.translation import gettext as _
from ninja.errors import HttpError

from accounts import events
from accounts.models import SecurityEvent
from config.sessions import IDLE, LONGEST

SHOWN_EVENTS = 20


def has_second_factor(user):
    return Authenticator.objects.filter(user=user, type=Authenticator.Type.TOTP).exists()


def second_factor_missing(user):
    """The installation requires a second factor, and this user has none yet."""
    return settings.REQUIRE_SECOND_FACTOR and not has_second_factor(user)


def require_password(request):
    """Refuse an operation when the password was not typed in the last minutes."""
    if not did_recently_reauthenticate(request):
        raise HttpError(403, _("Type your password again."))


def _ends_at(session):
    return min(
        session.last_seen_at + timedelta(seconds=IDLE),
        session.created_at + timedelta(seconds=LONGEST),
    )


def open_sessions(user):
    """Return the sessions that still work, and end the ones that passed a limit."""
    now = timezone.now()
    rows = []
    for session in UserSession.objects.purge_and_list(user):
        session.ends_at = _ends_at(session)
        if session.ends_at < now and not session.is_current():
            session.end()
        else:
            rows.append(session)
    return sorted(rows, key=lambda row: (not row.is_current(), -row.last_seen_at.timestamp()))


def end_sessions(request, session_id=None):
    """End one other session of the user, or every other one."""
    others = [row for row in open_sessions(request.user) if not row.is_current()]
    if session_id is not None:
        others = [row for row in others if row.pk == session_id]
        if not others:
            raise Http404
    for session in others:
        session.end()
    if others:
        events.record(request.user, SecurityEvent.Kind.SESSIONS_ENDED, request)


def _codes_left(user):
    codes = Authenticator.objects.filter(user=user, type=Authenticator.Type.RECOVERY_CODES).first()
    try:
        return len(codes.wrap().get_unused_codes()) if codes else None
    except ValidationError:
        return None  # The key of the secrets is missing.


def overview(request):
    user = request.user
    return {
        "second_factor": has_second_factor(user),
        "second_factor_required": settings.REQUIRE_SECOND_FACTOR,
        "codes_left": _codes_left(user),
        "sessions": [
            {
                "id": row.pk,
                "is_current": row.is_current(),
                "ip": row.ip,
                "user_agent": row.user_agent,
                "created_at": row.created_at,
                "last_seen_at": row.last_seen_at,
                "ends_at": row.ends_at,
            }
            for row in open_sessions(user)
        ],
        "events": list(SecurityEvent.objects.filter(user=user)[:SHOWN_EVENTS]),
    }
