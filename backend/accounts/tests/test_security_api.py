import time
from datetime import timedelta
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from allauth.mfa.models import Authenticator
from allauth.mfa.totp.internal.auth import format_hotp_value, hotp_value
from django.conf import settings
from django.contrib.sessions.models import Session
from django.core.cache import cache
from django.core.management import CommandError, call_command
from django.test import override_settings
from django.utils import timezone

from accounts.models import SecurityEvent
from accounts.tests.test_session_api import SessionApiTestCase
from config.sessions import IDLE, LONGEST, key_of
from config.testing import PASSWORD, Client

NEW_PASSWORD = "another-long-passphrase-77"


def code_of(secret, step=0):
    return format_hotp_value(hotp_value(secret, int(time.time()) // 30 + step))


class SecurityTestCase(SessionApiTestCase):
    def setUp(self):
        super().setUp()
        self.assertEqual(self.sign_in().status_code, 200)

    def security(self):
        response = self.get("/api/session/security")
        self.assertEqual(response.status_code, 200, response.content)
        return response.json()

    def kinds(self):
        return [event["kind"] for event in self.security()["events"]]

    def confirm_password(self, password=PASSWORD):
        return self.post("/api/auth/confirm-password", {"password": password})

    def turn_on(self):
        """Turn the second factor on. Return its secret and the recovery codes."""
        self.confirm_password()
        secret = self.get("/api/auth/second-factor").json()["meta"]["secret"]
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post("/api/auth/second-factor", {"code": code_of(secret)})
        self.assertEqual(response.status_code, 200, response.content)
        codes = self.get("/api/auth/recovery-codes").json()["data"]["unused_codes"]
        cache.clear()
        return secret, codes

    def another_browser(self):
        mine, self.client = self.client, Client(enforce_csrf_checks=True)
        return mine


class SessionStorageTests(SecurityTestCase):
    def test_the_database_does_not_have_what_the_cookie_has(self):
        token = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        stored = Session.objects.get().session_key
        self.assertEqual(stored, key_of(token))
        # What is in a copy of the database does not sign in.
        self.client.cookies[settings.SESSION_COOKIE_NAME] = stored
        self.assertIsNone(self.who())

    def test_signing_in_gives_a_new_token(self):
        self.another_browser()
        self.client.cookies[settings.SESSION_COOKIE_NAME] = "chosen-by-somebody"
        self.sign_in()
        token = self.client.cookies[settings.SESSION_COOKIE_NAME].value
        self.assertNotEqual(token, "chosen-by-somebody")
        self.assertEqual(self.who(), "ana")

    def later(self, seconds):
        now = time.time() + seconds
        return patch("config.sessions.time.time", return_value=now)

    def test_a_session_without_use_ends(self):
        self.who()
        with self.later(IDLE - 60):
            self.assertEqual(self.who(), "ana")
        # The request before started the count again.
        with self.later(2 * IDLE - 120):
            self.assertEqual(self.who(), "ana")
        with self.later(3 * IDLE):
            self.assertIsNone(self.who())

    def test_a_session_in_use_ends_after_the_longest_time(self):
        self.who()
        for step in range(1, LONGEST // (IDLE // 2)):
            with self.later(step * IDLE // 2):
                self.assertEqual(self.who(), "ana")
        with self.later(LONGEST + 60):
            self.assertIsNone(self.who())


class PasswordTests(SecurityTestCase):
    def change(self, current=PASSWORD, new=NEW_PASSWORD):
        return self.post("/api/auth/password", {"current_password": current, "new_password": new})

    def test_a_new_password_keeps_this_session_and_ends_the_others(self):
        mine = self.another_browser()
        self.sign_in()
        other, self.client = self.client, mine
        response = self.change()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.who(), "ana")
        self.assertEqual(len(self.security()["sessions"]), 1)
        self.assertEqual(self.kinds()[0], "NEW_PASSWORD")
        self.client = other
        self.assertIsNone(self.who())
        self.assertEqual(self.sign_in().status_code, 400)
        self.assertEqual(self.sign_in(password=NEW_PASSWORD).status_code, 200)

    def test_the_current_password_is_necessary_and_the_new_one_must_be_strong(self):
        for values, field in (
            ({"current": "wrong"}, "current_password"),
            ({"new": "123"}, "new_password"),
        ):
            with self.subTest(field=field):
                response = self.change(**values)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(response.json()["errors"][0]["param"], field)

    def test_it_needs_a_session_and_a_csrf_token(self):
        payload = {"current_password": PASSWORD, "new_password": NEW_PASSWORD}
        self.assertEqual(self.post("/api/auth/password", payload, csrf=False).status_code, 403)
        self.another_browser()
        self.assertEqual(self.change().status_code, 401)


class SecondFactorTests(SecurityTestCase):
    def test_turning_it_on_needs_the_password_and_a_right_code(self):
        secret = self.get("/api/auth/second-factor").json()["meta"]["secret"]
        self.assertEqual(
            self.post("/api/auth/second-factor", {"code": code_of(secret)}).status_code, 401
        )
        self.assertEqual(self.confirm_password("wrong").status_code, 400)
        self.assertEqual(self.confirm_password().status_code, 200)
        self.assertEqual(self.post("/api/auth/second-factor", {"code": "000000"}).status_code, 400)
        self.assertFalse(self.security()["second_factor"])
        meta = self.get("/api/auth/second-factor").json()["meta"]
        self.assertIn("<svg", meta["totp_svg"])
        self.assertIn("Tuxedo%20Finance", meta["totp_url"])

    def test_a_sign_in_asks_for_the_code(self):
        secret, codes = self.turn_on()
        self.assertEqual(len(codes), 10)
        body = self.security()
        self.assertEqual((body["second_factor"], body["codes_left"]), (True, 10))
        self.another_browser()
        response = self.sign_in()
        self.assertEqual(response.status_code, 401)
        flows = {flow["id"]: flow for flow in response.json()["data"]["flows"]}
        self.assertTrue(flows["mfa_authenticate"]["is_pending"])
        self.assertIsNone(self.who())
        self.assertEqual(self.get("/api/session/security").status_code, 401)
        self.assertEqual(self.post("/api/auth/code", {"code": "000000"}).status_code, 400)
        code = code_of(secret)
        self.assertEqual(self.post("/api/auth/code", {"code": code}).status_code, 200)
        self.assertEqual(self.who(), "ana")
        self.assertIn("WRONG_CODE", self.kinds())
        # The same code does not work again.
        self.another_browser()
        self.sign_in()
        self.assertEqual(self.post("/api/auth/code", {"code": code}).status_code, 400)

    def test_a_recovery_code_works_once(self):
        _, codes = self.turn_on()
        for status in (200, 400):
            self.another_browser()
            self.sign_in()
            response = self.post("/api/auth/code", {"code": codes[0]})
            self.assertEqual(response.status_code, status)
            if status == 200:
                self.assertEqual(self.security()["codes_left"], 9)

    def test_codes_have_a_limit(self):
        self.turn_on()
        self.another_browser()
        self.sign_in()
        codes = [
            self.post("/api/auth/code", {"code": "000000"}).json()["errors"][0]["code"]
            for _ in range(12)
        ]
        self.assertEqual(codes[0], "incorrect_code")
        self.assertNotEqual(codes[-1], "incorrect_code")

    def test_the_codes_are_shown_once_and_new_ones_replace_them(self):
        _, codes = self.turn_on()
        self.assertNotIn("unused_codes", self.get("/api/auth/recovery-codes").json()["data"])
        with self.captureOnCommitCallbacks(execute=True):
            new = self.post("/api/auth/recovery-codes").json()["data"]["unused_codes"]
        self.assertFalse(set(new) & set(codes))
        self.assertEqual(self.kinds()[0], "NEW_CODES")

    def test_turning_it_off_needs_the_password(self):
        self.turn_on()
        with patch(
            "allauth.account.internal.flows.reauthentication.did_recently_reauthenticate",
            return_value=False,
        ):
            self.assertEqual(self.delete("/api/auth/second-factor").status_code, 401)
        self.confirm_password()
        with self.captureOnCommitCallbacks(execute=True):
            self.assertEqual(self.delete("/api/auth/second-factor").status_code, 200)
        body = self.security()
        self.assertEqual((body["second_factor"], body["codes_left"]), (False, None))
        self.assertEqual(self.kinds()[0], "SECOND_FACTOR_OFF")

    def test_the_secrets_are_encrypted_and_the_key_can_be_replaced(self):
        secret, codes = self.turn_on()
        self.assertNotIn(secret, str(list(Authenticator.objects.values_list("data"))))
        before = Path(settings.KEY_FILE).read_text()
        call_command("replace_key", stdout=StringIO())
        self.assertNotEqual(Path(settings.KEY_FILE).read_text(), before)
        self.another_browser()
        self.sign_in()
        self.assertEqual(self.post("/api/auth/code", {"code": codes[0]}).status_code, 200)

    def test_without_the_key_the_code_is_refused_and_the_command_lets_the_owner_in(self):
        secret, _ = self.turn_on()
        with override_settings(KEY_FILE=Path(settings.KEY_FILE).with_name("lost.key")):
            self.assertIsNone(self.security()["codes_left"])
            with self.assertRaises(CommandError):
                call_command("replace_key", stdout=StringIO())
            self.another_browser()
            self.sign_in()
            response = self.post("/api/auth/code", {"code": code_of(secret)})
            self.assertEqual(response.status_code, 400, response.content)
            call_command("remove_second_factor", "ana", stdout=StringIO())
            self.assertEqual(self.sign_in().status_code, 200)
        self.assertIn("SECOND_FACTOR_OFF", self.kinds())

    def test_the_command_ends_the_sessions_and_names_an_unknown_user(self):
        self.turn_on()
        call_command("remove_second_factor", "ana", stdout=StringIO())
        self.assertIsNone(self.who())
        with self.assertRaises(CommandError):
            call_command("remove_second_factor", "nobody", stdout=StringIO())


class OpenSessionTests(SecurityTestCase):
    def test_the_owner_sees_the_sessions_and_ends_another_one(self):
        mine = self.another_browser()
        self.client.defaults["HTTP_USER_AGENT"] = "Phone"
        self.sign_in()
        phone, self.client = self.client, mine
        rows = self.security()["sessions"]
        self.assertEqual([row["is_current"] for row in rows], [True, False])
        self.assertEqual(rows[1]["user_agent"], "Phone")
        response = self.post("/api/session/security/end-sessions", {"session_id": rows[1]["id"]})
        self.assertEqual(len(response.json()["sessions"]), 1)
        self.assertEqual(response.json()["events"][0]["kind"], "SESSIONS_ENDED")
        self.client = phone
        self.assertIsNone(self.who())

    def test_every_other_session_ends_and_this_one_stays(self):
        mine = self.another_browser()
        self.sign_in()
        self.client = mine
        self.post("/api/session/security/end-sessions")
        self.assertEqual(self.who(), "ana")
        self.assertEqual(Session.objects.count(), 1)

    def test_a_session_that_passed_its_limit_is_not_listed(self):
        mine = self.another_browser()
        self.sign_in()
        self.client = mine
        now = timezone.now() + timedelta(seconds=IDLE + 60)
        with patch("django.utils.timezone.now", return_value=now):
            self.assertEqual(len(self.security()["sessions"]), 1)

    def test_the_sessions_and_events_of_another_user_are_out_of_reach(self):
        mine = self.security()["sessions"][0]["id"]
        self.another_browser()
        self.sign_in("bia")
        self.assertEqual(len(self.security()["sessions"]), 1)
        self.assertEqual(self.kinds(), ["SIGN_IN"])
        # The first request ends the ones that are not current; an unknown one is a 404.
        response = self.post("/api/session/security/end-sessions", {"session_id": mine})
        self.assertEqual(response.status_code, 404)

    def test_the_operations_need_a_session(self):
        self.another_browser()
        self.assertEqual(self.get("/api/session/security").status_code, 401)
        self.assertEqual(self.post("/api/session/security/end-sessions").status_code, 401)


class EventTests(SecurityTestCase):
    def test_a_wrong_password_is_recorded_for_a_user_that_exists(self):
        self.another_browser()
        self.sign_in(password="wrong")
        self.sign_in(username="typed-by-mistake", password="wrong")
        self.sign_in()
        self.assertEqual(self.kinds(), ["SIGN_IN", "WRONG_PASSWORD", "SIGN_IN"])

    def test_only_the_latest_events_are_kept(self):
        with patch("accounts.events.KEPT", 3):
            for _ in range(4):
                self.another_browser()
                self.sign_in()
        self.assertEqual(SecurityEvent.objects.filter(user=self.user).count(), 3)
