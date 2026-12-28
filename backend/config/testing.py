"""Shared base for API tests."""

import json
import os
from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.core.cache import cache
from django.http import HttpRequest
from django.test import Client as DjangoClient
from django.test import TestCase, override_settings
from django.utils import translation

from config.sessions import SessionStore

PASSWORD = "a-long-test-passphrase-42"


class Client(DjangoClient):
    """The client of Django, with the cookie of ``config.sessions``."""

    def force_login(self, user, backend=None):
        request = HttpRequest()
        request.session = SessionStore()
        login(request, user, backend or settings.AUTHENTICATION_BACKENDS[0])
        request.session.save()
        self.cookies[settings.SESSION_COOKIE_NAME] = request.session.token


class ApiTestCase(TestCase):
    """A JSON client that enforces CSRF, as a browser session does.

    ``self.user`` is signed in unless ``signed_in`` is False. ``self.other`` is
    a second user, for ownership tests.
    """

    signed_in = True

    def setUp(self):
        cache.clear()  # The sign-in throttle counts requests in the cache.
        # Each process has its own key: a test that replaces it must not close
        # the secrets of a test that runs at the same time.
        own_key = Path(settings.KEY_FILE).parent / str(os.getpid()) / "secrets.key"
        own = override_settings(KEY_FILE=own_key)
        own.enable()
        self.addCleanup(own.disable)
        # A request with a language leaves it active in this thread. The next
        # test must not create its user, and the default categories, in it.
        self.addCleanup(translation.deactivate_all)
        self.client = Client(enforce_csrf_checks=True)
        users = get_user_model().objects
        self.user = users.create_user("ana", "ana@example.test", PASSWORD)
        self.other = users.create_user("bia", "bia@example.test", PASSWORD)
        if self.signed_in:
            self.client.force_login(self.user)

    def csrf(self):
        self.client.get("/api/session")
        return self.client.cookies["csrftoken"].value

    def send(self, method, path, payload=None, *, csrf=True):
        headers = {"X-CSRFToken": self.csrf()} if csrf else {}
        return getattr(self.client, method)(
            path, data=json.dumps(payload or {}), content_type="application/json", headers=headers
        )

    def post(self, path, payload=None, **options):
        return self.send("post", path, payload, **options)

    def put(self, path, payload=None, **options):
        return self.send("put", path, payload, **options)

    def patch(self, path, payload=None, **options):
        return self.send("patch", path, payload, **options)

    def delete(self, path, **options):
        return self.send("delete", path, **options)

    def get(self, path, **query):
        return self.client.get(path, query)

    def assert_errors(self, response, status, *fields):
        """Assert an error response that names exactly ``fields``."""
        self.assertEqual(response.status_code, status, response.content)
        self.assertEqual(set(response.json().get("errors", {})), set(fields), response.content)
