"""Sessions that a copy of the database does not open.

The cookie holds a random token. The database keeps only its digest, as the
key of the session, so nobody signs in with what is in the file. The engine
and the middleware here are the ones of Django with that one difference.

A session also ends after ``IDLE`` without a request, and ``LONGEST`` after
the sign-in.
"""

import hashlib
import time

from django.conf import settings
from django.contrib.auth import logout
from django.contrib.sessions.backends.db import SessionStore as DatabaseStore
from django.contrib.sessions.middleware import SessionMiddleware as DjangoMiddleware
from django.utils.crypto import get_random_string

IDLE = 24 * 60 * 60
LONGEST = 14 * 24 * 60 * 60
#: How old the time of the last request can be before it is written again.
STEP = 10 * 60
STARTED, SEEN = "started_at", "seen_at"
TOKEN_LENGTH = 48
KEY_LENGTH = 40  # The column of Django: 160 bits of the digest.


def key_of(token):
    return hashlib.sha256(token.encode()).hexdigest()[:KEY_LENGTH]


class SessionStore(DatabaseStore):
    #: The token of a session that this store created, for the cookie.
    token = None

    def _get_new_session_key(self):
        while True:
            token = get_random_string(TOKEN_LENGTH)
            key = key_of(token)
            if not self.exists(key):
                self.token = token
                return key

    @classmethod
    def get_model_class(cls):
        return DatabaseStore.get_model_class()


class SessionMiddleware(DjangoMiddleware):
    def process_request(self, request):
        token = request.COOKIES.get(settings.SESSION_COOKIE_NAME)
        request.session = SessionStore(key_of(token) if token else None)
        request.session.token = token

    def process_response(self, request, response):
        response = super().process_response(request, response)
        cookie = response.cookies.get(settings.SESSION_COOKIE_NAME)
        if cookie is not None and cookie.value:
            token = request.session.token
            cookie.set(cookie.key, token, token)
        return response


def session_limits(get_response):
    """End a session that nobody used, or that is too old."""

    def middleware(request):
        if request.user.is_authenticated:
            now = time.time()
            session = request.session
            seen = session.get(SEEN, now)
            if now - seen > IDLE or now - session.get(STARTED, now) > LONGEST:
                logout(request)
            elif SEEN not in session or now - seen > STEP:
                session.setdefault(STARTED, now)
                session[SEEN] = now
                _seen(session)
        return get_response(request)

    return middleware


def _seen(session):
    from allauth.usersessions.models import UserSession
    from django.utils import timezone

    UserSession.objects.filter(session_key=session.session_key).update(last_seen_at=timezone.now())
