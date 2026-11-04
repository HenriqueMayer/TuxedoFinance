# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""R4 write services and their synchronization (transactions/commitments.py).

Each service writes one row and synchronizes; these tests read the derived
movements and invoices. ``TODAY`` is 2026-10-20, so the horizon is
2027-10-31.
"""
from datetime import date
from decimal import Decimal
from unittest.mock import patch

from django.core.exceptions import ValidationError

from banking.credits import invoice_gross_amount
from banking.models import BankMovement, CardInvoice
from transactions import commitments, schedule
from transactions.models import OccurrenceOverride, ScheduleAmount
from transactions.projection import ProjectionLimitExceeded
from transactions.services import sync_user_ledger
from transactions.tests.commitment_fixtures import CommitmentFixture, TODAY


D = Decimal


class CommitmentServiceTests(CommitmentFixture):
    def setUp(self):
        sync_user_ledger(self.user)

    def movements(self, item):
        prefix = f'transaction:{item.pk}:'
        return {movement.source_key.removeprefix(prefix): (str(movement.amount), movement.effective_date)
                for movement in BankMovement.objects.filter(source_key__startswith=prefix)}

    def test_an_amount_change_applies_from_its_month_only(self):
        before = self.movements(self.rent)
        row = commitments.change_amount_from(self.rent, date(2026, 6, 1), D('120.00'), user=self.user)
        self.assertEqual((row.effective_month, row.amount, row.user_id), (date(2026, 6, 1), D('120.00'), self.user.pk))
        after = self.movements(self.rent)
        self.assertEqual(set(after), set(before))
        for month, (amount, day) in after.items():
            self.assertEqual(amount, '120.00' if month >= '2026-06' else '100.00', month)
            self.assertEqual(day, before[month][1])
        # A second change of the same month replaces its amount; removing it restores the original.
        commitments.change_amount_from(self.rent, date(2026, 6, 1), D('130.00'), user=self.user)
        self.assertEqual(ScheduleAmount.objects.get().amount, D('130.00'))
        commitments.remove_amount_change(self.rent, date(2026, 6, 1), user=self.user)
        self.assertEqual(self.movements(self.rent), before)
        with self.assertRaises(ValidationError) as raised:
            commitments.remove_amount_change(self.rent, date(2026, 6, 1), user=self.user)
        self.assertEqual(raised.exception.message_dict, {'month': ['This month has no amount change.']})

    def test_service_errors_use_the_form_keys(self):
        cases = (
            (lambda: commitments.change_amount_from(self.rent, date(2026, 1, 1), D('5.00'), user=self.user), 'month'),
            (lambda: commitments.change_amount_from(self.rent, date(2026, 3, 1), D('100.00'), user=self.user),
             'amount'),
            (lambda: commitments.change_amount_from(self.rent, date(2026, 3, 2), D('5.00'), user=self.user), 'month'),
            (lambda: commitments.adjust_occurrence(self.rent, date(2026, 3, 1), user=self.user,
                                                   amount=D('100.00')), 'amount'),
            (lambda: commitments.adjust_occurrence(self.rent, date(2026, 3, 1), user=self.user,
                                                   date=date(2026, 4, 1)), 'date'),
            (lambda: commitments.skip_occurrence(self.rent, date(2025, 3, 1), user=self.user), 'month'),
            (lambda: commitments.confirm_occurrence(self.rent, date(2026, 3, 1), user=self.user), '__all__'),
            (lambda: commitments.restore_occurrence(self.rent, date(2026, 3, 1), user=self.user), 'month'),
        )
        for call, key in cases:
            with self.subTest(key=key), self.assertRaises(ValidationError) as raised:
                call()
            self.assertEqual(list(raised.exception.message_dict), [key])

    def test_a_skip_deletes_the_movement_and_restore_posts_it_again(self):
        commitments.skip_occurrence(self.rent, date(2026, 3, 1), user=self.user)
        self.assertNotIn('2026-03', self.movements(self.rent))
        commitments.restore_occurrence(self.rent, date(2026, 3, 1), user=self.user)
        self.assertEqual(self.movements(self.rent)['2026-03'], ('100.00', date(2026, 3, 10)))

    def test_an_adjusted_date_moves_the_effective_date(self):
        row = commitments.adjust_occurrence(self.rent, date(2026, 4, 1), user=self.user, date=date(2026, 4, 2))
        self.assertEqual((row.status, row.amount, row.date), ('ADJUSTED', None, date(2026, 4, 2)))
        self.assertEqual(self.movements(self.rent)['2026-04'], ('100.00', date(2026, 4, 2)))
        # A later skip replaces the adjustment.
        commitments.skip_occurrence(self.rent, date(2026, 4, 1), user=self.user)
        self.assertEqual(OccurrenceOverride.objects.get().status, 'SKIPPED')

    def test_confirmation_withholds_posts_on_the_confirmed_date_and_withholds_again_after_undo(self):
        before = self.movements(self.salary)
        commitments.set_confirmation(self.salary, True, date(2026, 9, 1), user=self.user)
        after = self.movements(self.salary)
        self.assertEqual(set(after), {month for month in before if month < '2026-09'})
        row = commitments.confirm_occurrence(self.salary, date(2026, 9, 1), user=self.user, amount=D('1010.00'),
                                             date=date(2026, 10, 3))
        self.assertEqual((row.status, row.amount, row.date), ('CONFIRMED', D('1010.00'), date(2026, 10, 3)))
        self.assertEqual(self.movements(self.salary)['2026-09'], ('1010.00', date(2026, 10, 3)))
        # The defaults: the expected amount and the earlier of the cash date and today.
        default = commitments.confirm_occurrence(self.salary, date(2026, 10, 1), user=self.user)
        self.assertEqual((default.amount, default.date), (None, date(2026, 10, 5)))
        commitments.restore_occurrence(self.salary, date(2026, 9, 1), user=self.user)
        self.assertNotIn('2026-09', self.movements(self.salary))
        self.assertEqual(self.movements(self.salary)['2026-10'], ('1000.00', date(2026, 10, 5)))
        with self.assertRaises(ValidationError) as raised:
            commitments.confirm_occurrence(self.salary, date(2026, 11, 1), user=self.user)
        self.assertEqual(raised.exception.message_dict, {'date': ['A confirmation date cannot be in the future.']})
        commitments.set_confirmation(self.salary, False, None, user=self.user)
        self.salary.refresh_from_db()
        self.assertEqual((self.salary.requires_confirmation, self.salary.confirmation_start), (False, None))
        self.assertEqual(set(self.movements(self.salary)), set(before))

    def test_a_confirmation_before_the_due_day_defaults_to_today(self):
        # Due on the 28th; today is 2026-10-20. The default date is the earlier of the two.
        phone = self.source('Phone', '80.00', 'ACCOUNT', date(2026, 1, 28))
        commitments.set_confirmation(phone, True, date(2026, 10, 1), user=self.user)
        self.assertNotIn('2026-10', self.movements(phone))
        row = commitments.confirm_occurrence(phone, date(2026, 10, 1), user=self.user)
        self.assertEqual((row.status, row.amount, row.date), ('CONFIRMED', None, TODAY))
        self.assertEqual(self.movements(phone)['2026-10'], ('80.00', TODAY))

    def test_card_amounts_change_the_statements_and_the_invoice_sources_agree(self):
        commitments.change_amount_from(self.gym, date(2026, 5, 1), D('60.00'), user=self.user)
        commitments.adjust_occurrence(self.gym, date(2026, 7, 1), user=self.user, amount=D('10.00'))
        commitments.skip_occurrence(self.gym, date(2026, 8, 1), user=self.user)
        invoices = {invoice.reference_month: invoice for invoice in CardInvoice.objects.filter(card=self.card)}
        self.assertEqual({month.isoformat()[:7]: str(invoices[month].amount) for month in (
            date(2026, 4, 1), date(2026, 5, 1), date(2026, 7, 1), date(2026, 9, 1))},
            {'2026-04': '50.00', '2026-05': '60.00', '2026-07': '10.00', '2026-09': '60.00'})
        self.assertNotIn(date(2026, 8, 1), invoices)
        self.client.force_login(self.user)
        for month in (date(2026, 5, 1), date(2026, 7, 1)):
            invoice = invoices[month]
            self.assertEqual(invoice_gross_amount(invoice), invoice.amount)
            response = self.client.get(f'/banking/invoices/{invoice.pk}/')
            self.assertEqual([(item.pk, amount) for item, amount in response.context['sources']],
                             [(self.gym.pk, invoice.amount)])
        self.assertEqual(str(self.fresh(self.gym).amount_through_month(2026, 8)), str(
            D('50.00') * 3 + D('60.00') * 2 + D('10.00')))

    def test_another_owners_source_is_refused(self):
        for call in (
            lambda: commitments.change_amount_from(self.foreign, date(2026, 3, 1), D('5.00'), user=self.user),
            lambda: commitments.skip_occurrence(self.foreign, date(2026, 3, 1), user=self.user),
            lambda: commitments.set_confirmation(self.foreign, True, date(2026, 3, 1), user=self.user),
        ):
            with self.subTest(call=call), self.assertRaises(ValidationError) as raised:
                call()
            self.assertEqual(raised.exception.message_dict,
                             {'__all__': ['This selection must belong to the transaction owner.']})
        self.assertEqual((ScheduleAmount.objects.count(), OccurrenceOverride.objects.count()), (0, 0))

    def test_projection_limit_rolls_the_write_back(self):
        before = self.movements(self.rent)
        with patch('transactions.commitments.sync_user_ledger', side_effect=ProjectionLimitExceeded()):
            with self.assertRaises(ProjectionLimitExceeded):
                commitments.skip_occurrence(self.rent, date(2026, 3, 1), user=self.user)
        self.assertFalse(OccurrenceOverride.objects.exists())
        self.assertEqual(self.movements(self.rent), before)

    def test_without_synchronization_the_ledger_is_stale_and_unchanged(self):
        before = self.movements(self.rent)
        commitments.skip_occurrence(self.rent, date(2026, 3, 1), user=self.user, synchronize=False)
        self.assertEqual(self.movements(self.rent), before)


class CommitmentReadModelTests(CommitmentFixture):
    def test_schedule_months_reports_each_month_with_its_actions(self):
        commitments.change_amount_from(self.salary, date(2026, 8, 1), D('1100.00'), user=self.user, synchronize=False)
        commitments.set_confirmation(self.salary, True, date(2026, 9, 1), user=self.user, synchronize=False)
        commitments.skip_occurrence(self.salary, date(2026, 7, 1), user=self.user, synchronize=False)
        commitments.confirm_occurrence(self.salary, date(2026, 9, 1), user=self.user, synchronize=False)
        rows = commitments.schedule_months(self.fresh(self.salary), date(2025, 11, 1), date(2026, 11, 1), today=TODAY)
        self.assertEqual(rows[0].month, date(2026, 1, 1))
        by_month = {row.month: row for row in rows}
        self.assertEqual([(row.month.month, row.status) for row in rows[5:]], [
            (6, schedule.SCHEDULED), (7, schedule.SKIPPED), (8, schedule.SCHEDULED), (9, schedule.CONFIRMED),
            (10, schedule.EXPECTED), (11, schedule.EXPECTED)])
        october = by_month[date(2026, 10, 1)]
        self.assertEqual((str(october.scheduled_amount), str(october.amount), october.cash_date, october.statement_due,
                          october.awaiting, october.due_passed), ('1100.00', '1100.00', date(2026, 10, 5), None,
                                                                  True, True))
        self.assertEqual((october.can_skip, october.can_adjust, october.can_confirm, october.can_restore,
                          october.can_change_from), (True, True, True, False, True))
        november = by_month[date(2026, 11, 1)]
        self.assertEqual((november.awaiting, november.can_confirm), (False, False))
        july = by_month[date(2026, 7, 1)]
        self.assertEqual((july.can_skip, july.can_adjust, july.can_restore, july.override.status),
                         (False, False, True, schedule.SKIPPED))
        self.assertFalse(by_month[date(2026, 1, 1)].can_change_from)
        self.assertEqual((by_month[date(2026, 9, 1)].can_confirm, by_month[date(2026, 9, 1)].can_restore), (False, True))

    def test_card_months_show_their_statement_due_date(self):
        rows = commitments.schedule_months(self.fresh(self.gym), date(2026, 1, 1), date(2026, 3, 1), today=TODAY)
        self.assertEqual([(row.month, row.statement_due, row.can_confirm) for row in rows], [
            (date(2026, 2, 1), date(2026, 2, 17), False), (date(2026, 3, 1), date(2026, 3, 17), False)])

    def test_default_change_month_is_the_next_occurrence(self):
        self.assertEqual(commitments.default_change_month(self.fresh(self.rent), TODAY), date(2026, 11, 1))
        self.assertEqual(commitments.default_change_month(self.fresh(self.rent), date(2026, 10, 10)),
                         date(2026, 10, 1))
        # The statement of October is due on 17 October, after 2026-10-15.
        self.assertEqual(commitments.default_change_month(self.fresh(self.gym), date(2026, 10, 15)), date(2026, 10, 1))
        future = self.source('Future', '9.00', 'ACCOUNT', date(2027, 3, 4))
        self.assertEqual(commitments.default_change_month(self.fresh(future), TODAY), date(2027, 4, 1))
        ended = self.source('Ended', '9.00', 'ACCOUNT', date(2026, 1, 4), fixed_until=date(2026, 3, 31))
        self.assertEqual(commitments.default_change_month(self.fresh(ended), TODAY), date(2026, 3, 1))
