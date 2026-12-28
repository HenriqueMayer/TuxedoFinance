"""The month of an amount follows the salary that pays it (decision 0013)."""

from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.test import SimpleTestCase

from banking.models import BankMovement, CreditCard
from ledger import schedule
from ledger.models import Transaction
from ledger.tests.test_income_api import URL, IncomeTestCase

ADVANCE = {"day": 20, "amount": "2000.00"}
REST = {"day": 5, "amount": "2800.00", "month_before": True}


class EngineTests(SimpleTestCase):
    def source(self, **changes):
        values = {
            "source_type": schedule.TRANSACTION,
            "source_id": 1,
            "date": date(2027, 1, 31),
            "amount": Decimal("10.00"),
            "flow": "INCOME",
            "instrument": schedule.instrument("ACCOUNT", 1, 1),
            "is_fixed": True,
            "month_shift": -1,
        }
        return schedule.ScheduleSource(**{**values, **changes})

    def months(self, source, window):
        return [
            (row.key, row.reference_month, row.cash_date, row.economic_date)
            for row in schedule.expand((source,), window)
        ]

    def test_a_receipt_counts_in_the_month_before_its_date(self):
        expected = [
            ("transaction:1:2026-12", date(2026, 12, 1), date(2027, 1, 31), date(2027, 1, 31)),
            ("transaction:1:2027-01", date(2027, 1, 1), date(2027, 2, 28), date(2027, 2, 28)),
        ]
        window = schedule.Window.months(date(2026, 11, 1), date(2027, 1, 1))
        # An amount change in a later month takes the path of the commitments.
        changed = self.source(amounts=((date(2027, 6, 1), Decimal("11.00")),))
        for source in (self.source(), changed):
            self.assertEqual(self.months(source, window), expected)

    def test_the_horizon_follows_the_date_of_the_cash(self):
        changed = self.source(amounts=((date(2027, 6, 1), Decimal("11.00")),))
        for source in (self.source(), changed):
            for horizon, count in (
                (date(2027, 1, 30), 0),
                (date(2027, 1, 31), 1),
                (date(2027, 2, 27), 1),
                (date(2027, 2, 28), 2),
            ):
                with self.subTest(horizon=horizon):
                    rows = self.months(source, schedule.Window.through(horizon))
                    self.assertEqual(len(rows), count)

    def test_the_last_month_of_the_calendar_has_no_receipt_after_it(self):
        window = schedule.Window.months(date(9999, 11, 1), date(9999, 12, 1))
        changed = self.source(amounts=((date(2027, 6, 1), Decimal("11.00")),))
        for source in (self.source(), changed):
            rows = self.months(source, window)
            self.assertEqual([row[2] for row in rows], [date(9999, 12, 31)])
            self.assertTrue(self.months(source, schedule.Window.through(date.max)))

    def test_an_amount_change_and_a_skipped_month_use_the_month_of_the_receipt(self):
        source = self.source(
            amounts=((date(2027, 1, 1), Decimal("12.00")),),
            overrides=(schedule.Override(date(2026, 12, 1), schedule.SKIPPED),),
        )
        rows = schedule.expand(
            (source,), schedule.Window.months(date(2026, 12, 1), date(2027, 1, 1))
        )
        self.assertEqual(
            [(row.reference_month, row.amount) for row in rows],
            [(date(2027, 1, 1), Decimal("12.00"))],
        )
        self.assertEqual(schedule.amount_steps(source)[0][0], date(2026, 12, 1))


class MonthOfAReceiptTests(IncomeTestCase):
    """Today is 2026-11-10."""

    def salary_in_two(self, **changes):
        return self.create(**{"start": "2026-12-01", "parts": [ADVANCE, REST], **changes})

    def month(self, month):
        """Return the income and the expenses of a month on each screen that shows them."""
        home = self.get("/api/reports/month", month=month).json()["result"]
        listed = self.get("/api/ledger/transactions", month=month).json()
        ahead = {row["month"][:7]: row for row in self.get("/api/plan/forecast").json()["months"]}[
            month
        ]
        home = (home["income"], home["expenses"]) if home else ("0.00", "0.00")
        screens = {
            home,
            (listed["income"], listed["expense"]),
            (ahead["income"], ahead["expenses"]),
        }
        screens = {tuple(map(Decimal, amounts)) for amounts in screens}
        self.assertEqual(len(screens), 1, f"{month}: {screens}")
        return home

    def test_the_example_of_the_decision_has_one_month_on_every_screen(self):
        self.salary_in_two()
        # The invoice closes on 24 December and is due on 7 January.
        card = CreditCard.objects.create(
            user=self.user, account=self.account, name="Azul", closing_day=24, due_day=7
        )
        self.record(amount="300.00", date="2026-12-10", instrument=f"credit:{card.pk}")
        self.record(amount="50.00", date="2027-01-10")
        self.assertEqual(self.month("2026-11"), ("0.00", "0.00"))
        self.assertEqual(self.month("2026-12"), ("4800.00", "300.00"))
        self.assertEqual(self.month("2027-01"), ("4800.00", "50.00"))
        months = self.get("/api/plan/forecast").json()["months"]
        # The account has 1000.00. December ends with what is left after its invoice.
        self.assertEqual([row["balance"] for row in months[:3]], ["1000.00", "5500.00", "10250.00"])

    def test_the_first_month_is_the_month_of_the_salary(self):
        body = self.salary_in_two()
        self.assertEqual(
            [entry.date for entry in self.entries()], [date(2026, 12, 20), date(2027, 1, 5)]
        )
        self.assertEqual(
            [(part["day"], part["month_before"], part["next_date"]) for part in body["parts"]],
            [(20, False, "2026-12-20"), (5, True, "2027-01-05")],
        )

    def test_the_cash_enters_the_account_on_its_date(self):
        self.salary_in_two()
        rest = Transaction.objects.get(month_before=True)
        movement = BankMovement.objects.get(source_key=f"transaction:{rest.pk}:2026-12")
        self.assertEqual(movement.effective_date, date(2027, 1, 5))

    def test_the_last_month_keeps_its_two_receipts(self):
        body = self.salary_in_two(until="2027-01-01")
        self.assertEqual(body["until"], "2027-01-01")
        self.assertEqual(self.month("2027-01")[0], "4800.00")
        self.assertEqual(self.month("2027-02")[0], "0.00")
        body = self.changed(body, until="2026-12-01")
        self.assertEqual(body["until"], "2026-12-01")
        self.assertEqual(self.month("2027-01")[0], "0.00")

    def test_the_month_of_a_receipt_changes_while_it_has_no_past_month(self):
        body = self.salary_in_two()
        body["parts"][1]["month_before"] = False
        body = self.changed(
            body,
            parts=[
                {key: part[key] for key in ("id", "day", "amount", "month_before")}
                for part in body["parts"]
            ],
        )
        self.assertEqual(
            [entry.date for entry in self.entries()], [date(2026, 12, 5), date(2026, 12, 20)]
        )
        self.assertEqual({part["month_before"] for part in body["parts"]}, {False})

    def test_with_past_months_the_month_of_a_receipt_does_not_change(self):
        body = self.create(start="2026-08-01", parts=[ADVANCE, REST])
        parts = [
            {"id": part["id"], "day": part["day"], "amount": part["amount"]}
            for part in body["parts"]
        ]
        self.assert_errors(self.change(body, parts=parts), 400, "parts")

    def test_a_new_receipt_of_an_old_income_starts_with_the_cash_of_this_month(self):
        body = self.create(start="2026-09-01", parts=[ADVANCE])
        part = body["parts"][0]
        self.changed(body, parts=[{"id": part["id"], "day": 20, "amount": part["amount"]}, REST])
        self.assertEqual(Transaction.objects.get(month_before=True).date, date(2026, 11, 5))

    def test_confirmation_starts_with_the_cash_of_the_current_month(self):
        self.create(start="2026-08-01", parts=[ADVANCE, REST], confirm=True)
        starts = Transaction.objects.values_list("month_before", "confirmation_start")
        self.assertEqual(dict(starts), {False: date(2026, 11, 1), True: date(2026, 10, 1)})

    def test_the_analysis_starts_with_the_month_of_the_first_receipt(self):
        from reports.analysis import first_month

        self.create(start="2026-08-01", parts=[REST])
        self.assertEqual(first_month(self.user, date(2026, 11, 10)), date(2026, 8, 1))

    def test_only_a_receipt_of_a_recurring_income_can_count_in_the_month_before(self):
        entry = self.record()
        with self.assertRaises(IntegrityError), transaction.atomic():
            Transaction.objects.filter(pk=entry["id"]).update(month_before=True)

    def test_the_income_is_the_owners_only(self):
        body = self.salary_in_two()
        self.client.force_login(self.other)
        self.assertEqual(self.get(f"{URL}/{body['id']}").status_code, 404)
