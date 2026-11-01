"""Daily request-local balances preserve exact cutoff and ownership semantics."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model

from banking.models import BankMovement
from banking.services import account_balances
from dashboard.ledger_read import LedgerReadContext
from dashboard.services import get_ledger_snapshot
from dashboard.tests.fixtures import DashboardFixture


class LedgerReadContextTests(DashboardFixture):
    def test_daily_prefixes_match_native_balances_before_and_after_opening(self):
        self.account.opening_date = date(2026, 9, 2)
        self.account.opening_balance = Decimal('100.00')
        self.account.save()
        for day, direction, amount in ((2, 'CREDIT', '0.01'), (2, 'CREDIT', '0.02'),
                                       (3, 'DEBIT', '20.01'), (8, 'CREDIT', '5.00')):
            BankMovement.objects.create(user=self.user, account=self.account,
                                        effective_date=date(2026, 9, day), direction=direction,
                                        kind=BankMovement.Kind.TRANSFER, amount=amount)
        reader = LedgerReadContext(self.user)
        for day in (1, 2, 3, 7, 8, 30):
            cutoff = date(2026, 9, day)
            self.assertEqual(reader.account_balances(cutoff), account_balances(self.user, cutoff))
        with self.assertNumQueries(0):
            self.assertEqual(reader.account_balances(date(2026, 9, 7))[0]['balance'], Decimal('80.02'))

    def test_reads_are_owned_and_a_new_request_observes_new_movements(self):
        other = get_user_model().objects.create_user('other-ledger-reader')
        reader = LedgerReadContext(self.user)
        reader.account_balances(date(2026, 9, 30))
        with self.assertRaisesRegex(ValueError, 'exactly one user'):
            get_ledger_snapshot(other, date(2026, 9, 30), ledger=reader)
        before = reader.account_balances(date(2026, 9, 30))[0]['balance']
        BankMovement.objects.create(user=self.user, account=self.account, effective_date=date(2026, 9, 3),
                                    direction='CREDIT', kind=BankMovement.Kind.TRANSFER, amount='10.00')
        self.assertEqual(LedgerReadContext(self.user).account_balances(date(2026, 9, 30))[0]['balance'], before + Decimal('10'))
