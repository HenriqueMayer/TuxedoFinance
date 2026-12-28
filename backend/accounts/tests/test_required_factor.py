import re

from allauth.mfa.totp.internal.auth import (
    format_hotp_value,
    hotp_value,
    yield_hotp_counters_from_time,
)
from django.test import override_settings

from config.api import api
from config.testing import PASSWORD, ApiTestCase

#: What a user needs to turn on the second factor, or to leave.
OPEN = {
    ("get", "/api/health"),
    ("get", "/api/session"),
    ("get", "/api/session/security"),
    ("post", "/api/session/logout"),
}


@override_settings(REQUIRE_SECOND_FACTOR=True)
class RequiredSecondFactorTests(ApiTestCase):
    def turn_on(self):
        self.post("/api/auth/confirm-password", {"password": PASSWORD})
        secret = self.get("/api/auth/second-factor").json()["meta"]["secret"]
        code = format_hotp_value(hotp_value(secret, next(yield_hotp_counters_from_time())))
        self.assertEqual(self.post("/api/auth/second-factor", {"code": code}).status_code, 200)

    def test_without_it_no_other_operation_answers(self):
        self.assertTrue(self.get("/api/session").json()["second_factor_missing"])
        token, seen = self.csrf(), 0
        for path, methods in api.get_openapi_schema()["paths"].items():
            for method in set(methods) - {"parameters"}:
                if (method, path) in OPEN:
                    continue
                address = re.sub(r"{[^}]+}", "1", path)
                answer = getattr(self.client, method)(address, headers={"X-CSRFToken": token})
                with self.subTest(f"{method} {path}"):
                    self.assertEqual(answer.status_code, 403)
                seen += 1
        self.assertGreater(seen, 80)

    def test_with_it_the_application_answers_and_it_cannot_be_turned_off(self):
        self.turn_on()
        self.assertFalse(self.get("/api/session").json()["second_factor_missing"])
        self.assertEqual(self.get("/api/reports/home").status_code, 200)
        self.assertTrue(self.get("/api/session/security").json()["second_factor_required"])
        self.assertEqual(self.delete("/api/auth/second-factor").status_code, 403)
        self.assertTrue(self.get("/api/session/security").json()["second_factor"])

    def test_a_user_without_it_can_leave(self):
        self.assertEqual(self.post("/api/session/logout").status_code, 204)

    @override_settings(REQUIRE_SECOND_FACTOR=False)
    def test_where_it_is_optional_nothing_changes(self):
        self.assertFalse(self.get("/api/session").json()["second_factor_missing"])
        self.assertEqual(self.get("/api/reports/home").status_code, 200)
