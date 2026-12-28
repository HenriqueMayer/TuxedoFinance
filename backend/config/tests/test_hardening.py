"""Requests that no screen sends must be refused, never fail or slow the server."""

import base64
import importlib.util
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.test import SimpleTestCase, override_settings

from config.testing import PASSWORD, ApiTestCase
from ledger.models import Category
from ledger.statement_parsers import parse_ofx

BACKEND = Path(settings.BASE_DIR)


class RefusedValueTests(ApiTestCase):
    """A value out of every range answers with 4xx."""

    def assert_refused(self, response):
        self.assertIn(response.status_code, (400, 404, 422), response.content[:300])

    def setUp(self):
        super().setUp()
        self.instrument = self.post(
            "/api/banking/accounts",
            {"bank_name": "Banco", "name": "Conta", "opening_balance": "10.00"},
        ).json()["id"]

    def entry(self, **changes):
        return {
            "title": "Feira",
            "amount": "10.00",
            "category_id": Category.objects.filter(user=self.user).first().pk,
            "instrument": self.instrument,
            **changes,
        }

    def test_text_that_is_not_unicode(self):
        self.client.logout()
        for path in ("login", "signup"):
            for field in ("username", "password"):
                values = {"username": "ana", "password": PASSWORD, "email": "a@example.test"}
                with self.subTest(path=path, field=field):
                    cache.clear()
                    self.assert_refused(self.post(f"/api/auth/{path}", {**values, field: "\ud800"}))

    def test_text_of_a_record_that_is_not_unicode(self):
        self.assert_refused(self.post("/api/ledger/transactions", self.entry(title="a\ud800")))

    def test_numbers_out_of_range(self):
        huge = 10**30
        for changes in (
            {"amount": "1E+400"},
            {"amount": "1E+30"},
            {"amount": "NaN"},
            {"date": "9999-12-31"},
            {"date": "0001-01-01"},
            {"date": "2026-11-01", "is_fixed": True, "fixed_until": "9999-12-31"},
            {"category_id": huge},
            {"instrument": f"account:{huge}"},
            {"instrument": "account:٣"},
            {"instrument": "account:²"},
        ):
            with self.subTest(changes=changes):
                self.assert_refused(self.post("/api/ledger/transactions", self.entry(**changes)))

    def test_a_record_number_out_of_range_in_the_address(self):
        for path in ("ledger/transactions", "banking/accounts", "imports"):
            with self.subTest(path=path):
                self.assert_refused(self.get(f"/api/{path}/{10**30}"))

    def test_a_filter_with_a_number_out_of_range(self):
        for number in (2**63, -(2**63) - 1):
            with self.subTest(number=number):
                self.assert_refused(self.get("/api/ledger/transactions", category=number))

    def test_months_out_of_range(self):
        for path in (
            "ledger/transactions",
            "plan/month",
            "reports/month",
            "reports/analysis",
        ):
            for month in ("0001-01", "9999-12", "0000-01", "2026-13", "٢٠٢٦-01"):
                with self.subTest(path=path, month=month):
                    response = self.get(f"/api/{path}", month=month, start=month, end=month)
                    self.assertLess(response.status_code, 500)

    def test_the_largest_accepted_amount_opens_everywhere_and_can_be_deleted(self):
        with self.captureOnCommitCallbacks(execute=True):
            response = self.post("/api/ledger/transactions", self.entry(amount="99999999999999.99"))
        if response.status_code != 200:
            self.assert_refused(response)
            with self.captureOnCommitCallbacks(execute=True):
                response = self.post(
                    "/api/ledger/transactions", self.entry(amount="999999999999.99")
                )
            self.assertEqual(response.status_code, 200, response.content)
        for path in ("reports/home", "ledger/transactions", "banking/wallet", "plan/month"):
            with self.subTest(path=path):
                self.assertEqual(self.get(f"/api/{path}").status_code, 200)
        with self.captureOnCommitCallbacks(execute=True):
            deleted = self.delete(f"/api/ledger/transactions/{response.json()['id']}")
        self.assertEqual(deleted.status_code, 204)


class SignInLimitTests(ApiTestCase):
    signed_in = False

    def attempt(self, forwarded, username):
        token = self.csrf()
        return self.client.post(
            "/api/auth/login",
            data={"username": username, "password": "not-the-password"},
            content_type="application/json",
            headers={"X-CSRFToken": token, "X-Forwarded-For": forwarded},
        ).json()["errors"][0]["code"]

    def test_a_header_of_the_visitor_does_not_start_a_new_count(self):
        answers = [self.attempt(f"198.51.100.{n}", f"user-{n}") for n in range(11)]
        self.assertEqual(answers, ["username_password_mismatch"] * 10 + ["too_many_login_attempts"])

    @override_settings(ALLAUTH_TRUSTED_PROXY_COUNT=1)
    def test_behind_a_proxy_only_the_address_that_the_proxy_adds_counts(self):
        answers = [self.attempt(f"198.51.100.{n}, 203.0.113.7", f"user-{n}") for n in range(11)]
        self.assertEqual(answers[-1], "too_many_login_attempts")
        self.assertEqual(
            self.attempt("198.51.100.1, 203.0.113.8", "ana"), "username_password_mismatch"
        )


class PrivateAnswerTests(ApiTestCase):
    def test_the_browser_keeps_no_answer_of_the_api(self):
        for path in (
            "/api/session",
            "/api/reports/home",
            "/api/ledger/categories/export",
            "/api/x",
        ):
            with self.subTest(path=path):
                self.assertIn("no-store", self.client.get(path).headers.get("Cache-Control", ""))


class StatementTimeTests(ApiTestCase):
    def test_a_file_of_open_records_is_refused_quickly(self):
        for blob in (
            b"<OFX>" + b"<STMTTRN>" * 200_000,
            b"<OFX>" + b"<STMTTRN>x</STMTTRN>" + b"<LEDGERBAL>" * 150_000,
            b"<OFX><CURDEF>BRL\n" + b"<STMTTRN" + b" " * 1_500_000,
            b"<OFX><STMTTRN><CURDEF" + b" " * 1_500_000 + b"</STMTTRN>",
        ):
            with self.subTest(blob=blob[:40]):
                started = time.perf_counter()
                try:
                    parse_ofx(blob)
                except Exception as error:
                    self.assertEqual(type(error).__name__, "ValidationError")
                self.assertLess(time.perf_counter() - started, 1)

    def test_the_file_is_read_before_the_database_is_locked(self):
        from django.db import connection

        account = self.post(
            "/api/banking/accounts",
            {"bank_name": "Banco", "name": "Conta", "opening_balance": "10.00"},
        ).json()["id"]
        depth = len(connection.savepoint_ids)
        seen = []

        def parse(blob, encoding="utf-8-sig"):
            seen.append(len(connection.savepoint_ids))
            return parse_ofx(blob, encoding)

        with mock.patch("ledger.statement_import.parse_ofx", side_effect=parse):
            self.post(
                "/api/imports",
                {
                    "account_id": int(account.split(":")[1]),
                    "file_name": "a.ofx",
                    "content": base64.b64encode(b"<OFX>").decode(),
                },
            )
        self.assertEqual(seen, [depth])


class InstallationTests(SimpleTestCase):
    CODE = (
        "from config import settings as s;"
        "print(s.ALLAUTH_TRUSTED_PROXY_COUNT, s.SECURE_HSTS_INCLUDE_SUBDOMAINS, s.SECURE_HSTS_PRELOAD,"
        " s.CACHES['default']['BACKEND'].rsplit('.')[-1])"
    )

    def settings_of(self, code=CODE, **environment):
        return subprocess.run(
            [sys.executable, "-c", code],
            cwd=BACKEND,
            env={
                "PATH": os.environ["PATH"],
                "TUXEDO_ENV_FILE": os.devnull,
                "TUXEDO_DATA_DIR": str(settings.DATA_DIR),
                **environment,
            },
            capture_output=True,
            text=True,
        )

    def test_the_example_key_does_not_start(self):
        result = self.settings_of(SECRET_KEY="replace-with-a-generated-secret-key")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("SECRET_KEY", result.stderr)

    def test_the_address_of_a_visitor_comes_from_the_proxy_only_when_there_is_one(self):
        self.assertEqual(
            self.settings_of(SECRET_KEY="k").stdout.split(),
            ["0", "False", "False", "DatabaseCache"],
        )
        self.assertEqual(
            self.settings_of(SECRET_KEY="k", HTTPS="True").stdout.split(),
            ["1", "False", "False", "DatabaseCache"],
        )

    def test_an_installation_for_other_devices_requires_the_second_factor(self):
        code = "from config import settings as s; print(s.REQUIRE_SECOND_FACTOR)"
        for https, value, expected in (
            ("False", "", "False"),
            ("True", "", "True"),
            ("True", "False", "False"),
            ("False", "True", "True"),
        ):
            with self.subTest(https=https, value=value):
                result = self.settings_of(
                    code, SECRET_KEY="k", HTTPS=https, TUXEDO_REQUIRE_SECOND_FACTOR=value
                )
                self.assertEqual(result.stdout.strip(), expected)

    def test_the_health_check_passes_the_redirect_to_https(self):
        spec = importlib.util.spec_from_file_location("healthcheck", BACKEND / "healthcheck.py")
        module = importlib.util.module_from_spec(spec)
        with (
            mock.patch("urllib.request.urlopen") as urlopen,
            mock.patch.dict(os.environ, {"HTTPS": "True"}),
        ):
            urlopen.return_value.__enter__.return_value.status = 200
            with self.assertRaises(SystemExit) as stop:
                spec.loader.exec_module(module)
        self.assertEqual(stop.exception.code, 0)
        self.assertEqual(urlopen.call_args.args[0].get_header("X-forwarded-proto"), "https")
