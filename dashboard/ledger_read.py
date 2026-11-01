# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owned, request-local daily balances for several reporting cutoffs."""
from bisect import bisect_right
from collections import defaultdict
from decimal import Decimal

from django.db.models import Case, DecimalField, F, Sum, When

from banking.models import BankAccount, BankMovement
from banking.services import _opening_balance_as_of
from banking.settlements import manual_invoice_obligations


ZERO = Decimal('0.00')
CENTS = Decimal('0.01')


class LedgerReadContext:
    """Reuse a read after reconciliation; never cache across requests or writes."""

    def __init__(self, user):
        self.user = user
        self._accounts = None
        self._daily = None
        self._obligations = {}

    def check_user(self, user):
        if user.pk != self.user.pk:
            raise ValueError('Ledger reads belong to exactly one user.')
        return self

    def _load(self):
        self._accounts = list(BankAccount.objects.filter(user=self.user).select_related('bank'))
        amount = DecimalField(max_digits=20, decimal_places=2)
        daily = BankMovement.objects.filter(user=self.user).order_by('account_id', 'effective_date').values(
            'account_id', 'effective_date',
        ).annotate(total=Sum(Case(
            When(direction=BankMovement.Direction.CREDIT, then=F('amount')),
            default=-F('amount'), output_field=amount,
        )))
        self._daily = defaultdict(lambda: ([], []))
        for row in daily:
            dates, totals = self._daily[row['account_id']]
            dates.append(row['effective_date'])
            # Persisted movements are cents. Restore that exact scale after
            # SQLite aggregation before accumulating independent calendar days.
            totals.append((totals[-1] if totals else ZERO) + row['total'].quantize(CENTS))

    def account_balances(self, as_of):
        if self._daily is None:
            self._load()
        rows = []
        for account in self._accounts:
            dates, totals = self._daily[account.pk]
            index = bisect_right(dates, as_of) - 1
            movement_total = totals[index] if index >= 0 else ZERO
            rows.append({'account': account, 'balance': _opening_balance_as_of(account, as_of) + movement_total})
        return rows

    def manual_obligations(self, as_of):
        if as_of not in self._obligations:
            self._obligations[as_of] = manual_invoice_obligations(self.user, as_of)
        return self._obligations[as_of]
