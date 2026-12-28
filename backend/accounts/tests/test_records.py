import csv
import io
import json
import zipfile
from unittest import mock

from django.apps import apps
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TransactionTestCase
from django.utils import timezone

from accounts import records
from accounts.models import SecurityEvent
from banking.models import BankAccount
from config.testing import PASSWORD, ApiTestCase, Client
from investments.models import Asset
from ledger.statements import ImportBatch, ImportedRow
from reports import demo


def counts():
    return {
        model._meta.label: model._base_manager.count()
        for model in apps.get_models(include_auto_created=True)
    }


class ExportTests(ApiTestCase):
    def file(self):
        answer = self.get("/api/session/records")
        self.assertEqual(answer.status_code, 200)
        self.assertIn("tuxedo-records-", answer.headers["Content-Disposition"])
        return zipfile.ZipFile(io.BytesIO(answer.content))

    def category(self, name):
        payload = {"name": name, "transaction_type": "EXPENSE"}
        self.assertEqual(self.post("/api/ledger/categories", payload).status_code, 200)

    def test_every_model_of_the_application_has_a_known_owner(self):
        """A new model belongs to a user, or is named here as one that does not."""
        of_nobody = {"backups.DailyWork"}
        ours = {
            "accounts",
            "backups",
            "banking",
            "connections",
            "ledger",
            "investments",
            "planning",
        }
        owned = {model._meta.label for model in records.owned_models()}
        labels = {model._meta.label for model in apps.get_models() if model._meta.app_label in ours}
        self.assertEqual(labels - owned, of_nobody)
        self.assertEqual(records.NOT_EXPORTED - owned, set())

    def test_the_file_has_the_records_of_the_user_and_of_nobody_else(self):
        self.category("Mine, with accent: pão")
        self.client.force_login(self.other)
        self.category("Of the other one")
        self.client.force_login(self.user)
        file = self.file()
        found = json.loads(file.read("records.json"))
        self.assertIn("Mine, with accent: pão", [row["name"] for row in found["Category"]])
        self.assertEqual(found["User"][0]["username"], "ana")
        for name in file.namelist():
            self.assertNotIn(b"Of the other one", file.read(name))

    def test_no_secret_leaves(self):
        text = b"".join(map(self.file().read, self.file().namelist()))
        self.assertNotIn(self.user.password.encode(), text)
        for name in ("Authenticator", "UserSession", "SavedAnswer"):
            self.assertNotIn(name.encode(), text)

    def test_a_spreadsheet_does_not_run_a_text(self):
        self.category("=HYPERLINK(1)")
        file = self.file()
        rows = csv.DictReader(io.StringIO(file.read("csv/Category.csv").decode("utf-8-sig")))
        self.assertIn("'=HYPERLINK(1)", [row["name"] for row in rows])
        exact = json.loads(file.read("records.json"))["Category"]
        self.assertIn("=HYPERLINK(1)", [row["name"] for row in exact])

    def test_the_export_is_recorded_and_needs_a_session(self):
        self.file()
        self.assertEqual(SecurityEvent.objects.first().kind, "RECORDS_EXPORTED")
        self.client.logout()
        self.assertEqual(self.get("/api/session/records").status_code, 401)


class DeleteTests(ApiTestCase):
    def confirm(self):
        self.post("/api/auth/confirm-password", {"password": PASSWORD})

    def test_it_needs_a_session_and_the_password(self):
        later = timezone.now().timestamp() + 3600
        with mock.patch("time.time", return_value=later):
            self.assertEqual(self.post("/api/session/delete-user").status_code, 403)
        self.client.logout()
        self.assertEqual(self.post("/api/session/delete-user").status_code, 401)
        self.assertEqual(get_user_model().objects.count(), 2)

    def test_the_user_leaves_and_the_other_one_stays(self):
        phone = Client()
        phone.force_login(self.user)
        self.confirm()
        self.assertEqual(self.post("/api/session/delete-user").status_code, 204)
        self.assertIsNone(self.get("/api/session").json()["user"])
        self.assertIsNone(phone.get("/api/session").json()["user"])
        self.assertEqual([user.username for user in get_user_model().objects.all()], ["bia"])


class DeleteEverythingTests(TransactionTestCase):
    """On a whole financial life, with real commits: the database checks the links."""

    def test_nothing_of_the_user_stays(self):
        empty = counts()
        demo.export("en")
        user = get_user_model().objects.get()
        # An opening position stops the usual deletion of an investment.
        self.assertTrue(any(asset.has_opening_position for asset in Asset.objects.all()))
        # The rows of a statement reach the user only through their import.
        batch = ImportBatch.objects.bulk_create(
            [ImportBatch(user=user, account=BankAccount.objects.first())]
        )[0]
        ImportedRow.objects.bulk_create(
            [ImportedRow(batch=batch, number=1, date="2026-01-01", amount=1)]
        )
        full = counts()
        self.assertGreater(full["ledger.Transaction"], 50)
        self.assertEqual(full["ledger.ImportedRow"], 1)
        records.delete(user)
        after = counts()
        # Django writes these itself, and they belong to nobody.
        for label in ("auth.Permission", "contenttypes.ContentType"):
            empty.pop(label), after.pop(label)
        self.assertEqual(after, empty)
        with connection.cursor() as cursor:
            self.assertEqual(cursor.execute("PRAGMA foreign_key_check").fetchall(), [])
