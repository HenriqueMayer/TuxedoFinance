"""The session of the browser, the preferences, and the security of the access.

Signing in, signing up, a new password and the second factor are operations of
django-allauth: see ``accounts.urls``.
"""

import datetime as dt
from typing import Literal

from django.contrib.auth import logout
from django.http import HttpResponse
from django.middleware.csrf import get_token
from ninja import Router, Schema
from ninja.security import django_auth

from accounts import access, events, records
from accounts.adapters import signup_is_open
from accounts.models import HOME_BLOCKS, SecurityEvent, UserPreference
from backups.services import is_owner
from config import clock
from connections import services as connections

router = Router()

DateFormat = Literal["DMY", "MDY"]
NumberFormat = Literal["COMMA", "POINT"]
HomeBlock = Literal[HOME_BLOCKS]


class UserOut(Schema):
    username: str
    email: str


class PreferencesOut(Schema):
    date_format: DateFormat
    #: COMMA: 1.234,56. POINT: 1,234.56. For every number that is shown or typed.
    number_format: NumberFormat
    home_blocks: list[HomeBlock]

    @staticmethod
    def resolve_home_blocks(preferences):
        # A stored name that this version no longer has is dropped.
        return [name for name in preferences.home_blocks if name in HOME_BLOCKS]


class SessionOut(Schema):
    user: UserOut | None
    preferences: PreferencesOut | None
    allow_signups: bool
    #: Until the user turns the second factor on, the other operations answer 403.
    second_factor_missing: bool
    #: The first user, who sees the backups.
    manages_backups: bool
    #: The installation uses a bank service, or the user still has a connection.
    connects_banks: bool


class OpenSessionOut(Schema):
    id: int
    is_current: bool
    ip: str
    user_agent: str
    created_at: dt.datetime
    last_seen_at: dt.datetime
    #: When the session ends without a request before.
    ends_at: dt.datetime


class SecurityEventOut(Schema):
    kind: Literal[tuple(SecurityEvent.Kind.values)]
    at: dt.datetime
    ip: str | None
    user_agent: str


class SecurityOut(Schema):
    second_factor: bool
    #: The installation requires it, so it cannot be turned off.
    second_factor_required: bool
    #: The recovery codes that were not used. None: there are none, or their key is missing.
    codes_left: int | None
    sessions: list[OpenSessionOut]
    #: The latest ones, newest first.
    events: list[SecurityEventOut]


class EndSessionsIn(Schema):
    #: Without it, every other session ends. The current one never does: that is a sign-out.
    session_id: int | None = None


class PreferencesIn(Schema):
    date_format: DateFormat | None = None
    number_format: NumberFormat | None = None
    #: The shown blocks in order. An empty list hides every block.
    home_blocks: list[HomeBlock] | None = None


def session_of(request):
    user = request.user if request.user.is_authenticated else None
    return {
        "user": user,
        "preferences": UserPreference.for_user(user) if user else None,
        "allow_signups": signup_is_open(),
        "second_factor_missing": bool(user) and access.second_factor_missing(user),
        "manages_backups": bool(user) and is_owner(user),
        "connects_banks": bool(user) and connections.are_used(user),
    }


@router.get("", auth=None, response=SessionOut, summary="Read the current session")
def read_session(request):
    # The client reads the CSRF cookie that this call sets, then sends it back
    # in the X-CSRFToken header of every state-changing request.
    get_token(request)
    return session_of(request)


@router.post("/logout", auth=django_auth, response={204: None}, summary="Sign out")
def sign_out(request):
    logout(request)
    return 204, None


@router.patch("/preferences", response=PreferencesOut, summary="Change the preferences")
def change_preferences(request, payload: PreferencesIn):
    preferences = UserPreference.for_user(request.user)
    changes = payload.dict(exclude_none=True)
    if "home_blocks" in changes:
        # Each block once, in the order given.
        changes["home_blocks"] = list(dict.fromkeys(changes["home_blocks"]))
    for field, value in changes.items():
        setattr(preferences, field, value)
    if changes:
        preferences.save(update_fields=list(changes))
    return preferences


@router.get(
    "/security",
    auth=django_auth,
    response=SecurityOut,
    summary="Read the second factor, the sessions and the events",
)
def read_security(request):
    return access.overview(request)


@router.post("/security/end-sessions", response=SecurityOut, summary="End other sessions")
def end_sessions(request, payload: EndSessionsIn):
    access.end_sessions(request, payload.session_id)
    return access.overview(request)


@router.get("/records", summary="Take out every record of the user, as a ZIP file")
def export_records(request):
    content = records.export(request.user)
    events.record(request.user, SecurityEvent.Kind.RECORDS_EXPORTED, request)
    response = HttpResponse(content, content_type="application/zip")
    name = f"tuxedo-records-{clock.today().isoformat()}.zip"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


@router.post("/delete-user", response={204: None}, summary="Delete the user with every record")
def delete_user(request):
    """The password comes just before (``confirm-password``). There is no way back."""
    access.require_password(request)
    records.delete(request.user)
    logout(request)
    return 204, None
