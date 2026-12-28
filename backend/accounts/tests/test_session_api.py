from django.contrib.auth import get_user_model
from django.test import override_settings

from accounts.models import UserPreference
from config.testing import PASSWORD, ApiTestCase


class SessionApiTestCase(ApiTestCase):
    signed_in = False

    def sign_in(self, username="ana", password=PASSWORD, **options):
        return self.post("/api/auth/login", {"username": username, "password": password}, **options)

    def who(self):
        user = self.client.get("/api/session").json()["user"]
        return user and user["username"]


def params(response):
    return {error.get("param") for error in response.json()["errors"]}


@override_settings(ALLOW_SIGNUPS=True)
class ReadSessionTests(SessionApiTestCase):
    def test_anonymous_session_has_no_user_and_sets_the_csrf_cookie(self):
        response = self.client.get("/api/session")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {
                "user": None,
                "preferences": None,
                "allow_signups": True,
                "second_factor_missing": False,
                "manages_backups": False,
                "connects_banks": False,
            },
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
        self.assertEqual(self.sign_in().status_code, 200)
        self.assertEqual(self.who(), "ana")

    def test_wrong_password_and_unknown_user_get_the_same_answer(self):
        wrong = self.sign_in(password="not-the-password")
        unknown = self.sign_in(username="nobody")
        self.assertEqual(wrong.status_code, 400)
        self.assertEqual(wrong.json(), unknown.json())
        self.assertIsNone(self.who())

    def test_sign_in_without_a_csrf_token_is_refused(self):
        self.assertEqual(self.sign_in(csrf=False).status_code, 403)
        self.assertIsNone(self.who())

    def test_a_missing_field_is_a_field_error(self):
        response = self.post("/api/auth/login", {"username": "ana"})
        self.assertEqual((response.status_code, params(response)), (400, {"password"}))

    def test_attempts_for_one_user_have_a_limit_from_any_address(self):
        for number in range(10):
            self.client.defaults["REMOTE_ADDR"] = f"198.51.100.{number}"
            self.sign_in(password="not-the-password")
        self.assertEqual(self.sign_in().status_code, 400)
        self.assertIsNone(self.who())
        # Another user is not affected.
        self.client.defaults["REMOTE_ADDR"] = "198.51.100.200"
        self.assertEqual(self.sign_in("bia").status_code, 200)

    def test_the_answer_is_in_the_language_of_the_request(self):
        self.client.defaults["HTTP_ACCEPT_LANGUAGE"] = "pt-BR"
        text = self.sign_in(password="not-the-password").content.decode()
        self.assertIn("senha", text)


class SignOutTests(SessionApiTestCase):
    def test_sign_out_ends_the_session(self):
        self.sign_in()
        self.assertEqual(self.post("/api/session/logout").status_code, 204)
        self.assertIsNone(self.who())

    def test_sign_out_needs_a_session(self):
        self.assertEqual(self.post("/api/session/logout").status_code, 401)

    def test_sign_out_without_a_csrf_token_is_refused(self):
        self.sign_in()
        self.assertEqual(self.post("/api/session/logout", csrf=False).status_code, 403)
        self.assertEqual(self.who(), "ana")


@override_settings(ALLOW_SIGNUPS=True)
class SignUpTests(SessionApiTestCase):
    new_user = {"username": "caio", "email": "caio@example.test", "password": PASSWORD}

    def sign_up(self, **changes):
        return self.post("/api/auth/signup", {**self.new_user, **changes})

    def test_sign_up_creates_the_user_and_opens_a_session(self):
        response = self.sign_up()
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(self.who(), "caio")
        self.assertTrue(get_user_model().objects.get(username="caio").check_password(PASSWORD))

    def test_the_email_is_optional(self):
        payload = {"username": "caio", "password": PASSWORD}
        self.assertEqual(self.post("/api/auth/signup", payload).status_code, 200)
        self.assertEqual(self.who(), "caio")

    def test_a_new_owner_starts_with_the_number_format_of_the_language(self):
        for language, number_format in (("pt-BR", "COMMA"), ("en", "POINT")):
            with self.subTest(language=language):
                self.client.cookies.clear()
                self.client.defaults["HTTP_ACCEPT_LANGUAGE"] = language
                response = self.sign_up(username=f"novo-{number_format}", email="")
                self.assertEqual(response.status_code, 200, response.content)
                preferences = self.client.get("/api/session").json()["preferences"]
                self.assertEqual(preferences["number_format"], number_format)

    def test_weak_password_and_taken_username_are_field_errors(self):
        response = self.sign_up(username="ana", password="12345")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(params(response), {"username", "password"})
        self.assertEqual(get_user_model().objects.count(), 2)

    @override_settings(ALLOW_SIGNUPS=False)
    def test_closed_registration_refuses_sign_up(self):
        self.assertEqual(self.sign_up().status_code, 403)
        self.assertFalse(get_user_model().objects.filter(username="caio").exists())
        self.assertFalse(self.client.get("/api/session").json()["allow_signups"])

    @override_settings(ALLOW_SIGNUPS=None)
    def test_without_a_setting_only_the_first_user_signs_up(self):
        self.assertEqual(self.sign_up().status_code, 403)
        get_user_model().objects.all().delete()
        self.assertTrue(self.client.get("/api/session").json()["allow_signups"])
        self.assertEqual(self.sign_up().status_code, 200)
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
        preferences = UserPreference.for_user(self.user)
        preferences.home_blocks = ["retired", "left"]
        preferences.save()
        self.assertEqual(
            self.client.get("/api/session").json()["preferences"]["home_blocks"], ["left"]
        )
