from django.contrib.auth import get_user_model
from django.test import override_settings

from config.testing import PASSWORD, ApiTestCase


class SessionApiTestCase(ApiTestCase):
    signed_in = False

    def sign_in(self, username="ana", password=PASSWORD):
        return self.post("/api/session/login", {"username": username, "password": password})


class ReadSessionTests(SessionApiTestCase):
    def test_anonymous_session_has_no_user_and_sets_the_csrf_cookie(self):
        response = self.client.get("/api/session")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(), {"user": None, "preferences": None, "allow_signups": True}
        )
        self.assertIn("csrftoken", response.cookies)

    def test_signed_in_session_returns_the_user_and_default_preferences(self):
        self.sign_in()
        body = self.client.get("/api/session").json()
        self.assertEqual(body["user"], {"username": "ana", "email": "ana@example.test"})
        self.assertEqual(
            body["preferences"],
            {
                "date_format": "DMY",
                "number_format": "POINT",
                "home_blocks": ["left", "spending", "due", "worth", "goals"],
            },
        )


class SignInTests(SessionApiTestCase):
    def test_correct_credentials_open_a_session(self):
        response = self.sign_in()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["username"], "ana")

    def test_wrong_password_and_unknown_user_get_the_same_answer(self):
        wrong = self.sign_in(password="not-the-password")
        unknown = self.sign_in(username="nobody")
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.json(), unknown.json())
        self.assertIsNone(self.client.get("/api/session").json()["user"])

    def test_sign_in_without_a_csrf_token_is_refused(self):
        response = self.post(
            "/api/session/login", {"username": "ana", "password": PASSWORD}, csrf=False
        )
        self.assertEqual(response.status_code, 403)

    def test_missing_field_is_reported_by_name(self):
        response = self.post("/api/session/login", {"username": "ana"})
        self.assertEqual(response.status_code, 422)
        self.assertIn("password", response.json()["errors"])

    def test_sign_in_is_throttled(self):
        for _ in range(10):
            self.sign_in(password="not-the-password")
        self.assertEqual(self.sign_in().status_code, 429)


class SignOutTests(SessionApiTestCase):
    def test_sign_out_ends_the_session(self):
        self.sign_in()
        self.assertEqual(self.post("/api/session/logout").status_code, 204)
        self.assertIsNone(self.client.get("/api/session").json()["user"])

    def test_sign_out_needs_a_session(self):
        self.assertEqual(self.post("/api/session/logout").status_code, 401)

    def test_sign_out_without_a_csrf_token_is_refused(self):
        self.sign_in()
        self.assertEqual(self.post("/api/session/logout", csrf=False).status_code, 403)
        self.assertIsNotNone(self.client.get("/api/session").json()["user"])


class SignUpTests(SessionApiTestCase):
    new_user = {"username": "caio", "email": "caio@example.test", "password": PASSWORD}

    def test_sign_up_creates_the_user_and_opens_a_session(self):
        response = self.post("/api/session/signup", self.new_user)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["user"]["username"], "caio")
        self.assertTrue(get_user_model().objects.get(username="caio").check_password(PASSWORD))

    def test_a_new_owner_starts_with_the_number_format_of_the_language(self):
        for language, number_format in (("pt-BR", "COMMA"), ("en", "POINT")):
            with self.subTest(language=language):
                user = {**self.new_user, "username": f"novo-{number_format}"}
                self.client.logout()
                response = self.client.post(
                    "/api/session/signup",
                    data=user,
                    content_type="application/json",
                    headers={"X-CSRFToken": self.csrf(), "Accept-Language": language},
                )
                self.assertEqual(response.json()["preferences"]["number_format"], number_format)

    def test_weak_password_and_taken_username_are_field_errors(self):
        response = self.post(
            "/api/session/signup", {"username": "ana", "email": "", "password": "12345"}
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(set(response.json()["errors"]), {"username", "email", "password"})
        self.assertEqual(get_user_model().objects.count(), 2)

    @override_settings(ALLOW_SIGNUPS=False)
    def test_closed_registration_refuses_sign_up(self):
        response = self.post("/api/session/signup", self.new_user)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(get_user_model().objects.filter(username="caio").exists())
        self.assertFalse(self.client.get("/api/session").json()["allow_signups"])


class PreferencesTests(SessionApiTestCase):
    def test_owner_changes_one_preference_and_keeps_the_other(self):
        self.sign_in()
        response = self.patch("/api/session/preferences", {"date_format": "MDY"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["date_format"], "MDY")
        self.assertEqual(response.json()["number_format"], "POINT")

    def test_owner_chooses_how_numbers_are_written(self):
        self.sign_in()
        response = self.patch("/api/session/preferences", {"number_format": "POINT"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["number_format"], "POINT")
        # The choice is stored, and it is the owner's own.
        self.assertEqual(
            self.client.get("/api/session").json()["preferences"]["number_format"], "POINT"
        )
        self.assertEqual(self.user.preferences.date_format, "DMY")

    def test_an_unknown_number_format_is_refused(self):
        self.sign_in()
        response = self.patch("/api/session/preferences", {"number_format": "SPACE"})
        self.assertEqual(response.status_code, 422)
        self.user.preferences.refresh_from_db()
        self.assertEqual(self.user.preferences.number_format, "POINT")

    def test_preferences_need_a_session(self):
        response = self.patch("/api/session/preferences", {"date_format": "MDY"})
        self.assertEqual(response.status_code, 401)


class HomeBlocksTests(SessionApiTestCase):
    def blocks(self, value):
        return self.patch("/api/session/preferences", {"home_blocks": value})

    def test_the_owner_reorders_and_hides_blocks(self):
        self.sign_in()
        self.assertEqual(self.blocks(["due", "left"]).json()["home_blocks"], ["due", "left"])
        self.assertEqual(
            self.client.get("/api/session").json()["preferences"]["home_blocks"], ["due", "left"]
        )
        self.assertEqual(self.blocks([]).json()["home_blocks"], [])

    def test_a_repeated_block_is_kept_once_and_an_unknown_one_is_refused(self):
        self.sign_in()
        self.assertEqual(self.blocks(["due", "due", "left"]).json()["home_blocks"], ["due", "left"])
        self.assertEqual(self.blocks(["due", "nonsense"]).status_code, 422)
        self.assertEqual(self.user.preferences.home_blocks, ["due", "left"])

    def test_a_stored_block_that_no_longer_exists_is_not_returned(self):
        self.sign_in()
        self.user.preferences.home_blocks = ["retired", "left"]
        self.user.preferences.save()
        self.assertEqual(
            self.client.get("/api/session").json()["preferences"]["home_blocks"], ["left"]
        )
