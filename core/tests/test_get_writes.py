# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""SQL writes issued by authenticated page GETs (2.0.0 plan, R3).

Release 2.0.0 removes writes from page loads
(docs/v2/architecture.md#r3-page-loads-without-writes). This audit sends a GET
to every named route of the financial workspaces and settings and records the
routes that issue INSERT, UPDATE or DELETE statements. Each pass has an
allowlist of the routes that may write, with the reason. A pass fails when a
route writes without an entry and when an entry no longer writes. POST-only
routes are requested too and must refuse the GET with 405.

Since R3 step A, the views that synchronized the ledger on GET call
``transactions.services.ensure_ledger_current``. It synchronizes only when the
ledger is stale: the ``LedgerSyncState`` of the owner records no
synchronization as of today, or a ledger input changed after it.

Method:

* One synthetic owner has data for every route. The fixture is built and
  synchronized under a fixed clock on ``TODAY``, the financial date of
  ``NOW`` (``core.clock.local_date``). Its ledger is then current.
* Same-day pass (``WRITING_ROUTES``): before each GET, a new source
  transaction is inserted through the ORM without synchronization. Its
  ``post_save`` receiver marks the ledger stale, so a view that calls
  ``ensure_ledger_current`` must synchronize and write the derived movement.
* Later-day pass: the clock moves to ``LATER``, a later financial day. On it,
  the automatic card's 2026-11 invoice (due 2026-11-17) changes from Scheduled
  to Paid, and the horizon adds movements and a statement. No source is
  inserted. Each route gets two GETs in one savepoint. The first GET of the
  day may write only for ``LATER_DAY_FIRST_GET`` routes; the second GET may
  write only for ``LATER_DAY_SECOND_GET`` routes. A spy on
  ``transactions.services._sync_user_ledger``, which every
  ``sync_user_ledger`` call runs, also requires one synchronization on the
  first GET of each ``LEDGER_SYNC_ROUTES`` route and none on every second GET,
  because a repeated synchronization of the same day writes nothing. The spy
  also counts a view that calls ``sync_user_ledger`` directly.
* Each request, or pair of requests, runs in a savepoint that is rolled back,
  so every route starts from the same state.
* Writes to ``django_session`` and the ``auth_user.last_login`` update are
  ignored. Writes to every other table count.

Limits:

* The passes cover one owner, its named routes, one later day and one ORM
  change. They do not show which derived rows each route reads.
* The owner has a ``UserPreference``, as after signup. ``UserPreference.for_user``
  uses ``get_or_create``, so the first GET of a user without a preference (for
  example one created with ``createsuperuser``) inserts that row. This audit
  does not record that conditional write.
"""
import re
from collections import Counter
from contextlib import nullcontext
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from typing import NamedTuple
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import URLResolver, get_resolver, reverse

from accounts.models import UserPreference
from banking.credits import save_invoice_credit
from core import clock
from banking.models import (
    Bank, BankAccount, CardInvoice, CardInvoiceCredit, CreditCard, DebitCard,
    ExchangeRate, InvoicePayment, LoyaltyEntry, LoyaltyProgram,
)
from banking.services import create_reward_redemption, create_transfer
from banking.settlements import save_invoice_payment
from categories.models import Category
from dashboard.selection import attach_details
from ingestion.services import confirm_batch, decision_digest, map_csv_batch, save_review, stage_statement
from ingestion.tests.samples import MAPPING
from investments.models import Asset, Investment, InvestmentProduct, PriceObservation
from investments.services import sync_investment_ledger
from planning.models import CategoryBudget, FinancialGoal, GoalAllocation
from planning.services import save_allocation, save_budget
from sandbox.models import ScenarioDraft
from transactions.models import LedgerSyncState, Transaction
from transactions.services import _sync_user_ledger, ensure_ledger_current, sync_user_ledger


NOW = datetime(2026, 10, 20, 15, 0, tzinfo=dt_timezone.utc)
TODAY = clock.local_date(NOW)
# A later financial day for the later-day pass. On it, the 2026-11 invoice of
# the automatic card, due 2026-11-17, changes from Scheduled to Paid.
LATER = datetime(2026, 11, 17, 15, 0, tzinfo=dt_timezone.utc)
OPENING = date(2026, 1, 1)
REDIRECT, POST_ONLY = 302, 405
GATES_OPEN = frozenset({'wealth', 'imports'})

# Route label -> reason. Labels come from ``GetWriteAuditTests.routes``.
#
# The view calls transactions.services.ensure_ledger_current. On a stale
# ledger, it synchronizes: it inserts the derived movement of an
# unsynchronized source, updates date-dependent rows of a later day and
# records LedgerSyncState. Package 2.3 (R3 step B) removes this group.
LEDGER_SYNC_ROUTES = {
    'dashboard:index': 'ensure_ledger_current synchronizes a stale ledger (DashboardIndexView.get_context_data).',
    'analytics:index': 'ensure_ledger_current synchronizes a stale ledger (DashboardReportsView.get_context_data).',
    'analytics:index [HTMX reports-charts]': (
        'ensure_ledger_current synchronizes a stale ledger (DashboardReportsView.get_context_data).'),
    'analytics:index [HTMX finance-monthly-analysis]': (
        'ensure_ledger_current synchronizes a stale ledger (DashboardReportsView.get_context_data).'),
    'dashboard:wealth [review gate open]': ('ensure_ledger_current synchronizes a stale ledger (wealth_view); '
                                            'the closed review gate keeps it unreachable.'),
    'banking:list': 'ensure_ledger_current synchronizes a stale ledger (BankListView.dispatch).',
    'banking:detail': 'ensure_ledger_current synchronizes a stale ledger (BankDetailView.dispatch).',
    'banking:invoices': ('ensure_ledger_current synchronizes a stale ledger (InvoiceListView.get_queryset, '
                         'inherited by InvoiceCardListView).'),
    'banking:card_invoices': 'ensure_ledger_current synchronizes a stale ledger (InvoiceListView.get_queryset).',
    'banking:invoice_detail': 'ensure_ledger_current synchronizes a stale ledger (invoice_detail).',
    'planning:budgets': 'ensure_ledger_current synchronizes a stale ledger (planning.views.budgets).',
}
# Documented R3 exception: the Plan cash workspace stores a private capture
# (sandbox.cash_captures.store_capture) on every GET. Every store also issues
# the DELETE that prunes expired captures, even when no row matches. Package
# 4.5 removes this group with the old Plan views.
CAPTURE_ROUTES = {
    'planning:index': 'Stores the private cash capture of the latest saved plan (UPDATE created_at, DELETE prune).',
    'planning:index [new plan]': 'Stores a new private cash capture (INSERT, DELETE prune).',
    'planning:cash_draft': 'Stores the private cash capture of the opened plan (UPDATE created_at, DELETE prune).',
    'sandbox:draft_detail [cash plan]': ('Stores the private cash capture through the Plan cash workspace '
                                         '(UPDATE created_at, DELETE prune).'),
}

# Same-day pass: a GET after an ORM change of a ledger input. Remove an entry
# when its route stops writing.
WRITING_ROUTES = {**LEDGER_SYNC_ROUTES, **CAPTURE_ROUTES}

# Later-day pass, first GET of the day. synced_on is before LATER, so the
# ledger views synchronize once.
LATER_DAY_FIRST_GET = {
    **{label: f'First GET of a later day. {reason}' for label, reason in LEDGER_SYNC_ROUTES.items()},
    **CAPTURE_ROUTES,
}
# Later-day pass, second GET of the same day: the ledger is current, so only
# the capture routes write.
LATER_DAY_SECOND_GET = dict(CAPTURE_ROUTES)

# Named routes outside this audit, with the reason. The inventory test requires
# every other named route in a namespaced URLconf to have at least one request.
# The Django admin and the language switch (no namespace) are not scanned.
EXCLUDED_ROUTES = {
    'pages:landing': 'Public cover page; an authenticated visitor is redirected to Home.',
    'accounts:login': 'Authentication entry point.',
    'accounts:signup': 'Authentication entry point; its response depends on ALLOW_SIGNUPS.',
    'accounts:logout': 'POST-only authentication action.',
}

TABLE = re.compile(r'^\s*(?P<kind>INSERT|UPDATE|DELETE)\b(?:\s+OR\s+\w+)?(?:\s+INTO|\s+FROM)?\s+"(?P<table>[^"]+)"',
                   re.IGNORECASE)
LAST_LOGIN = re.compile(r'^\s*UPDATE\s+"auth_user"\s+SET\s+"last_login"\s*=\s*[^,]+?\s+WHERE\s', re.IGNORECASE)
# django.db.backends.utils.CursorDebugWrapper.debug_sql logs executemany calls
# with this prefix ("?" when the parameter count is unknown).
EXECUTEMANY_PREFIX = re.compile(r'^\s*(?:\d+|\?) times: ')
IGNORED_TABLES = frozenset({'django_session'})


class Route(NamedTuple):
    label: str
    name: str
    args: tuple = ()
    query: dict | None = None
    headers: dict | None = None
    status: int = 200
    features: frozenset | None = None


def route(name, *args, variant='', **options):
    """Describe one GET request; ``variant`` distinguishes requests to one route."""
    return Route(f'{name} [{variant}]' if variant else name, name, args, **options)


def htmx(target):
    """Headers of an HTMX island request that is not boosted."""
    return {'HX-Request': 'true', 'HX-Target': target}


def counted_writes(queries):
    """Return ``(operation, sql)`` for each write statement that the audit counts.

    An operation is ``"INSERT banking_bankmovement"``, for example. A write
    whose table cannot be parsed still counts. Django logs an ``executemany``
    call as ``"<count> times: <sql>"``; the prefix is removed before the
    statement is classified, so these writes count too.
    """
    counted = []
    for query in queries:
        sql = EXECUTEMANY_PREFIX.sub('', query['sql'], count=1)
        if not sql.lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE')):
            continue
        match = TABLE.match(sql)
        table = match['table'] if match else '<unparsed>'
        if table in IGNORED_TABLES or LAST_LOGIN.match(sql):
            continue
        counted.append((f"{match['kind'].upper()} {table}" if match else table, sql))
    return counted


def named_routes():
    """Return ``namespace:name`` for each named route of the namespaced URLconfs."""
    names = set()
    for entry in get_resolver().url_patterns:
        if isinstance(entry, URLResolver) and entry.namespace and entry.namespace != 'admin':
            names.update(f'{entry.namespace}:{pattern.name}' for pattern in entry.url_patterns if pattern.name)
    return names


def describe(label, statements):
    """Summarize the writes of one route for a failure message."""
    operations = Counter(operation for operation, _sql in statements)
    summary = ', '.join(f'{operation} x{count}' for operation, count in sorted(operations.items()))
    return f'  {label}: {summary}\n    first: {statements[0][1][:240]}'


def clean_save(instance):
    instance.full_clean()
    instance.save()
    return instance


class GetWriteAuditTests(TestCase):
    @classmethod
    def setUpClass(cls):
        # The clock must be fixed before setUpTestData synchronizes the fixture.
        clock = patch('django.utils.timezone.now', return_value=NOW)
        clock.start()
        cls.addClassCleanup(clock.stop)
        super().setUpClass()

    @classmethod
    def setUpTestData(cls):
        cls.user = get_user_model().objects.create_user('get-write-audit-owner')
        # Signup creates the preference; without it, the first GET would insert it.
        UserPreference.objects.create(user=cls.user, base_currency='BRL', date_format='DMY')
        cls.expense = Category.objects.create(user=cls.user, name='Audit expenses', transaction_type='EXPENSE')
        cls.income = Category.objects.create(user=cls.user, name='Audit income', transaction_type='INCOME')
        cls.bank = Bank.objects.create(user=cls.user, name='Audit bank')
        cls.account = clean_save(BankAccount(user=cls.user, bank=cls.bank, name='Checking', currency='BRL',
                                             opening_balance=Decimal('5000.00'), opening_date=OPENING))
        cls.savings = clean_save(BankAccount(user=cls.user, bank=cls.bank, name='Savings', currency='BRL',
                                             opening_balance=Decimal('1000.00'), opening_date=OPENING))
        cls.debit = clean_save(DebitCard(user=cls.user, account=cls.account, name='Audit debit'))
        cls.card = clean_save(CreditCard(user=cls.user, account=cls.account, name='Automatic card',
                                         closing_day=10, due_day=17))
        cls.manual_card = clean_save(CreditCard(user=cls.user, account=cls.account, name='Manual card',
                                                closing_day=5, due_day=12, manual_settlement_from=OPENING))
        cls.create_sources()
        cls.create_banking_records()
        cls.create_investments()
        sync_user_ledger(cls.user)
        cls.create_invoice_records()
        cls.create_plans()
        cls.create_imports()
        cls.save_drafts()
        sync_user_ledger(cls.user)

    @classmethod
    def source(cls, title, amount, channel, **values):
        instruments = {'ACCOUNT': {'bank_account': cls.account}, 'PIX': {'bank_account': cls.account},
                       'DEBIT_CARD': {'debit_card': cls.debit}, 'CREDIT_CARD': {'credit_card': cls.card}}
        values = {'transaction_type': 'EXPENSE', 'category': cls.expense, **instruments[channel], **values}
        return clean_save(Transaction(user=cls.user, title=title, amount=Decimal(amount), payment_channel=channel,
                                      **values))

    @classmethod
    def create_sources(cls):
        cls.purchase = cls.source('Groceries', '80.00', 'ACCOUNT', date=date(2026, 10, 5))
        cls.source('Pharmacy', '45.00', 'DEBIT_CARD', date=date(2026, 10, 3))
        cls.source('Salary', '6000.00', 'ACCOUNT', transaction_type='INCOME', category=cls.income,
                   date=date(2026, 1, 5), is_fixed=True)
        cls.source('Rent', '1800.00', 'PIX', date=date(2026, 1, 8), is_fixed=True)
        cls.source('Streaming', '39.90', 'CREDIT_CARD', date=date(2026, 3, 12), is_fixed=True)
        cls.installment = cls.source('Laptop', '3000.00', 'CREDIT_CARD', date=date(2026, 8, 12), installments=6)
        cls.source('Dinner', '150.00', 'CREDIT_CARD', credit_card=cls.manual_card, date=date(2026, 9, 20))

    @classmethod
    def create_banking_records(cls):
        cls.transfer = create_transfer(user=cls.user, source_account=cls.account, destination_account=cls.savings,
                                       source_amount=Decimal('500.00'), destination_amount=Decimal('500.00'),
                                       date=date(2026, 10, 2))
        cls.rate = clean_save(ExchangeRate(user=cls.user, from_currency='USD', to_currency='BRL',
                                           rate=Decimal('5.40000000'), effective_date=date(2026, 10, 1)))
        cls.program = clean_save(LoyaltyProgram(user=cls.user, name='Audit miles', bank=cls.bank, unit_name='Miles'))
        cls.program.cards.add(cls.card)
        cls.entry = clean_save(LoyaltyEntry(user=cls.user, program=cls.program, direction='CREDIT', kind='ADJUSTMENT',
                                            amount=Decimal('10000.00'), date=date(2026, 9, 1)))
        cls.redemption = create_reward_redemption(
            user=cls.user, program=cls.program, points=Decimal('2000.00'), target_account=cls.account,
            target_amount=Decimal('40.00'), date=date(2026, 10, 1), iof_amount=Decimal('1.50'),
            iof_account=cls.account, notes='Audit redemption')

    @classmethod
    def create_investments(cls):
        cls.product = clean_save(InvestmentProduct(user=cls.user, bank=cls.bank, name='Audit brokerage'))
        cls.asset = clean_save(Asset(user=cls.user, name='Audit fund', code='AUDITFUND',
                                     asset_class='FIXED_INCOME', currency='BRL'))
        cls.operation = clean_save(Investment(
            user=cls.user, product=cls.product, asset=cls.asset, kind='DEPOSIT', quantity=Decimal('10'),
            unit_price=Decimal('100'), cash_amount=Decimal('1000.00'), source_account=cls.account,
            date=date(2026, 9, 15)))
        sync_investment_ledger(cls.operation)
        cls.price = clean_save(PriceObservation(user=cls.user, asset=cls.asset, date=date(2026, 10, 15),
                                                unit_price=Decimal('101.50'), source='Synthetic statement'))

    @classmethod
    def create_invoice_records(cls):
        cls.invoice = CardInvoice.objects.get(card=cls.card, reference_month=date(2026, 10, 1))
        cls.credit = save_invoice_credit(CardInvoiceCredit(
            user=cls.user, card=cls.card, category=cls.expense, title='Cashback', amount=Decimal('20.00'),
            date=date(2026, 10, 2), reference_month=date(2026, 10, 1)), user=cls.user)
        manual_invoice = CardInvoice.objects.get(card=cls.manual_card, reference_month=date(2026, 10, 1))
        cls.payment = save_invoice_payment(InvoicePayment(
            user=cls.user, invoice=manual_invoice, account=cls.account, amount=Decimal('100.00'),
            date=date(2026, 10, 12)))

    @classmethod
    def create_plans(cls):
        cls.budget = save_budget(CategoryBudget(user=cls.user, category=cls.expense, month=TODAY.replace(day=1),
                                                currency='BRL', amount=Decimal('1500.00')))
        cls.goal = FinancialGoal.objects.create(user=cls.user, name='Emergency fund', target_amount=Decimal('10000.00'),
                                                currency='BRL', target_date=date(2027, 12, 31))
        cls.allocation = save_allocation(GoalAllocation(user=cls.user, goal=cls.goal, bank_account=cls.savings,
                                                        amount=Decimal('500.00')))

    @classmethod
    def create_imports(cls):
        def stage(name, line):
            batch, _created = stage_statement(cls.user, cls.account.pk, f'Date,Text,Amount,Id\n{line}\n'.encode(),
                                              name, 'CSV')
            return batch

        cls.staged = stage('staged.csv', '2026-10-07,Staged fee,-3.00,audit-staged')
        cls.ready = stage('ready.csv', '2026-10-08,Ready fee,-4.00,audit-ready')
        map_csv_batch(cls.user, cls.ready.pk, MAPPING)
        cls.confirmed = stage('confirmed.csv', '2026-10-09,Confirmed fee,-5.00,audit-confirmed')
        map_csv_batch(cls.user, cls.confirmed.pk, MAPPING)
        row = cls.confirmed.rows.get()
        save_review(cls.user, cls.confirmed.pk, {row.pk: {
            'action': 'CREATE', 'category_id': cls.expense.pk, 'matched_movement_id': None, 'invoice_id': None,
            'counterparty_account_id': None, 'counterparty_amount': None}})
        cls.confirmed.refresh_from_db()
        confirm_batch(cls.user, cls.confirmed.pk, decision_digest(cls.confirmed))

    @classmethod
    def save_drafts(cls):
        # Saved plans come from their own save actions, so their payloads match real drafts.
        client = Client()
        client.force_login(cls.user)
        responses = [
            client.post(reverse('sandbox:index'), {'action': 'save', 'draft_name': 'Audit monthly plan',
                                                   'gross_salary': '8000', 'planning_month': '2026-10'}),
            client.post(reverse('sandbox:simulation'), {
                'action': 'save', 'draft_name': 'Audit yield', 'currency': 'BRL', 'start_month': '2026-10',
                'months': '12', 'initial_balance': '1000', 'rate': '1', 'rate_period': 'monthly',
                'contribution': '100', 'withdrawal': '0'}),
        ]
        opened = client.get(reverse('planning:index'), {'new': '1'})
        data = opened.context['form'].data.copy()
        for key, value in {'snapshot': opened.context['snapshot_token'], 'action': 'save', 'name': 'Audit cash plan',
                           'incomes-0-id': 'salary', 'incomes-0-label': 'Pay', 'incomes-0-amount': '2000',
                           'incomes-0-date': '2026-10-25', 'incomes-0-recurrence': 'monthly'}.items():
            data[key] = value
        # Lists keep both selected accounts; posting the QueryDict would send only its last value.
        responses.append(client.post(reverse('planning:index'), dict(data.lists())))
        for response in responses:
            if response.status_code != REDIRECT:
                context = response.context or {}
                errors = context.get('errors') or getattr(context.get('form'), 'errors', None)
                raise AssertionError(f'A fixture draft was not saved ({response.status_code}): {errors}')
        drafts = {draft.kind: draft for draft in ScenarioDraft.objects.filter(user=cls.user)}
        cls.budget_draft, cls.yield_draft, cls.cash_draft = (drafts[kind] for kind in ('budget', 'yield', 'cash_flow'))

    def setUp(self):
        self.client.force_login(self.user)

    def make_ledger_stale(self):
        # Write views synchronize after saving. A direct ORM insert does not, so
        # a view that synchronizes on GET must insert this source's movement.
        Transaction.objects.create(
            user=self.user, title='Unsynchronized purchase', amount=Decimal('10.00'), transaction_type='EXPENSE',
            category=self.expense, payment_channel='ACCOUNT', bank_account=self.account, date=TODAY)

    def chart_details(self, scope, series, row, **options):
        """Request the composition endpoint with a token signed by the product helper."""
        data = {'points': [{}]}
        attach_details(data, self.user, scope, [row], [series], **options)
        token = parse_qs(urlsplit(data['points'][0]['details'][0]).query)['token'][0]
        return route('dashboard:chart_details', variant=scope, query={'token': token})

    def routes(self, today=TODAY):
        """Return the audited requests; chart details use the month of ``today``."""
        month_row = {'date': today.replace(day=1)}
        drafts = {'draft': [self.budget_draft.pk, self.yield_draft.pk, self.cash_draft.pk]}
        position = (self.product.pk, self.asset.pk)
        return [
            route('accounts:settings'),
            # Home and Analytics, including the HTMX islands of Analytics.
            route('dashboard:index'),
            route('dashboard:reports', status=REDIRECT),
            route('dashboard:wealth', status=REDIRECT),
            route('dashboard:wealth', variant='review gate open', features=GATES_OPEN),
            self.chart_details('ledger', 'balance', month_row, projected=True, forecast_from=today.isoformat()),
            self.chart_details('cashflow', 'expenses', month_row),
            self.chart_details('categories', 'expenses', {'id': self.expense.pk},
                               period=f'{today:%Y-%m}', cutoff=today.isoformat()),
            self.chart_details('portfolio', 'total', month_row, purpose=None, opening_date='2025-11-01'),
            self.chart_details('portfolio-flow', 'deposits', month_row, purpose=None),
            route('analytics:index'),
            route('analytics:index', variant='HTMX reports-charts', headers=htmx('reports-charts')),
            route('analytics:index', variant='HTMX finance-monthly-analysis', headers=htmx('finance-monthly-analysis')),
            route('analytics:investments'),
            route('analytics:investments', variant='HTMX investments-charts', headers=htmx('investments-charts')),
            # Transactions and categories.
            route('transactions:list'),
            route('transactions:export'),
            route('transactions:create'),
            route('transactions:update', self.purchase.pk),
            route('transactions:duplicate', self.purchase.pk),
            route('transactions:effect', self.installment.pk),
            route('transactions:split', self.purchase.pk),
            route('transactions:delete', self.purchase.pk),
            route('categories:list'),
            route('categories:create'),
            route('categories:export'),
            route('categories:import'),
            route('categories:delete_all'),
            route('categories:update', self.expense.pk),
            route('categories:delete', self.expense.pk),
            # Banking.
            route('banking:invoices'),
            route('banking:card_invoices', self.card.pk),
            route('banking:invoice_detail', self.invoice.pk),
            route('banking:invoice_credit_create', self.invoice.pk),
            route('banking:invoice_credit_edit', self.credit.pk),
            route('banking:invoice_credit_delete', self.credit.pk),
            route('banking:invoice_payment_edit', self.payment.pk),
            route('banking:invoice_payment_delete', self.payment.pk),
            route('banking:list'),
            route('banking:color', self.bank.pk),
            route('banking:create'),
            route('banking:detail', self.bank.pk),
            route('banking:update', self.bank.pk),
            route('banking:delete', self.bank.pk),
            route('banking:account_create'),
            route('banking:account_update', self.account.pk),
            route('banking:account_planning', self.account.pk, status=POST_ONLY),
            route('banking:position_planning', *position, status=POST_ONLY),
            route('banking:account_delete', self.account.pk),
            route('banking:debit_card_create'),
            route('banking:debit_card_update', self.debit.pk),
            route('banking:debit_card_delete', self.debit.pk),
            route('banking:credit_card_create'),
            route('banking:credit_card_update', self.card.pk),
            route('banking:credit_card_delete', self.card.pk),
            route('banking:programs'),
            route('banking:program_entries', self.program.pk),
            route('banking:program_create'),
            route('banking:program_update', self.program.pk),
            route('banking:program_delete', self.program.pk),
            route('banking:transfer_update', self.transfer.pk),
            route('banking:transfer_delete', self.transfer.pk),
            route('banking:transfer_create'),
            route('banking:entry_create'),
            route('banking:entry_update', self.entry.pk),
            route('banking:entry_delete', self.entry.pk),
            route('banking:redemption_update', self.redemption.pk, status=REDIRECT),
            route('banking:redemption_create'),
            route('banking:exchange_rates'),
            route('banking:exchange_rate_create'),
            route('banking:exchange_rate_update', self.rate.pk),
            route('banking:exchange_rate_delete', self.rate.pk),
            # Investments.
            route('investments:list'),
            route('investments:list', variant='HTMX investment-position-list',
                  headers=htmx('investment-position-list')),
            route('investments:list', variant='HTMX investments-charts', headers=htmx('investments-charts')),
            route('investments:guided_create'),
            route('investments:position_detail', *position),
            route('investments:position_update', *position),
            route('investments:charts', status=REDIRECT),
            route('investments:operations'),
            route('investments:operations', variant='HTMX investment-movements', headers=htmx('investment-movements')),
            route('investments:prices'),
            route('investments:create_price'),
            route('investments:update_price', self.price.pk),
            route('investments:delete_price', self.price.pk),
            route('investments:create'),
            route('investments:yield_preview', status=POST_ONLY),
            route('investments:settings'),
            route('investments:create_product'),
            route('investments:update_product', self.product.pk),
            route('investments:delete_product', self.product.pk),
            route('investments:create_asset'),
            route('investments:update_asset', self.asset.pk),
            route('investments:delete_asset', self.asset.pk),
            route('investments:archive_asset', self.asset.pk, status=POST_ONLY),
            route('investments:restore_asset', self.asset.pk, status=POST_ONLY),
            route('investments:update', self.operation.pk),
            route('investments:delete', self.operation.pk),
            # Scenarios and the Plan area.
            route('sandbox:index'),
            route('sandbox:simulation'),
            route('sandbox:drafts'),
            route('sandbox:compare', query=drafts),
            route('sandbox:draft_detail', self.budget_draft.pk, variant='monthly plan'),
            route('sandbox:draft_detail', self.yield_draft.pk, variant='yield simulation'),
            route('sandbox:draft_detail', self.cash_draft.pk, variant='cash plan'),
            route('sandbox:draft_duplicate', self.budget_draft.pk, status=POST_ONLY),
            route('sandbox:draft_delete', self.budget_draft.pk),
            route('planning:index'),
            route('planning:index', variant='new plan', query={'new': '1'}),
            route('planning:cash_draft', self.cash_draft.pk),
            route('planning:tools', status=REDIRECT),
            route('planning:budgets'),
            route('planning:budget_create'),
            route('planning:budget_update', self.budget.pk),
            route('planning:budget_delete', self.budget.pk, status=POST_ONLY),
            route('planning:budget_copy', status=POST_ONLY),
            route('planning:goals'),
            route('planning:goal_create'),
            route('planning:goal_detail', self.goal.pk),
            route('planning:goal_update', self.goal.pk),
            route('planning:goal_archive', self.goal.pk, status=POST_ONLY),
            route('planning:allocation_create', self.goal.pk),
            route('planning:allocation_update', self.goal.pk, self.allocation.pk),
            route('planning:allocation_delete', self.allocation.pk, status=POST_ONLY),
            route('planning:signals'),
            route('planning:signals_settings'),
            route('planning:signal_decision', status=POST_ONLY),
            # Statement imports. Gated routes redirect while the review gate is closed.
            route('ingestion:index', status=REDIRECT),
            route('ingestion:index', variant='review gate open', features=GATES_OPEN),
            route('ingestion:history'),
            route('ingestion:mapping', self.staged.pk, status=REDIRECT),
            route('ingestion:mapping', self.staged.pk, variant='review gate open', features=GATES_OPEN),
            route('ingestion:review', self.ready.pk, status=REDIRECT),
            route('ingestion:review', self.ready.pk, variant='review gate open', features=GATES_OPEN),
            route('ingestion:confirmation', self.ready.pk, status=REDIRECT),
            route('ingestion:confirmation', self.ready.pk, variant='review gate open', features=GATES_OPEN),
            route('ingestion:detail', self.confirmed.pk),
            route('ingestion:undo', self.confirmed.pk, status=REDIRECT),
            route('ingestion:undo', self.confirmed.pk, variant='review gate open', features=GATES_OPEN),
        ]

    def get(self, item):
        """Send one GET; return its counted writes, status and number of synchronizations.

        sync_user_ledger looks up _sync_user_ledger in its module at call
        time, so the spy counts every synchronization of the page load: through
        ensure_ledger_current and through a direct sync_user_ledger import.
        """
        gates = override_settings(REVIEWED_FEATURES=item.features) if item.features is not None else nullcontext()
        with gates, patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            with CaptureQueriesContext(connection) as queries:
                response = self.client.get(reverse(item.name, args=item.args), item.query or {},
                                           headers=item.headers or {})
        return counted_writes(queries.captured_queries), response.status_code, synchronization.call_count

    def request(self, item):
        """Return the counted writes and the status of one GET after an ORM source change."""
        with transaction.atomic():
            self.make_ledger_stale()
            statements, status, _synchronizations = self.get(item)
            transaction.set_rollback(True)
        return statements, status

    def later_day_requests(self, item):
        """Return ``[(writes, status, synchronizations)] * 2`` of two GETs on the later day."""
        with transaction.atomic():
            results = [self.get(item), self.get(item)]
            transaction.set_rollback(True)
        return results

    def assert_writers(self, writers, failed, allowlist, name):
        """Fail when the writing routes differ from ``allowlist``, in both directions."""
        unexpected = sorted(writers.keys() - allowlist.keys())
        obsolete = sorted(allowlist.keys() - writers.keys() - failed)
        problems = []
        if unexpected:
            problems.append(f'These GET routes write but have no {name} entry:\n'
                            + '\n'.join(describe(label, writers[label]) for label in unexpected))
        if obsolete:
            problems.append(f'These GET routes no longer write. Remove them from {name}:\n'
                            + '\n'.join(f'  {label}' for label in obsolete))
        if problems:
            self.fail('\n\n'.join(problems))

    def test_fixture_is_synchronized_and_an_orm_source_makes_it_stale(self):
        with CaptureQueriesContext(connection) as queries:
            self.assertFalse(ensure_ledger_current(self.user))
            sync_user_ledger(self.user)
        self.assertEqual(counted_writes(queries.captured_queries), [])
        self.make_ledger_stale()
        self.assertIsNone(LedgerSyncState.objects.get(user=self.user).synced_on)
        with CaptureQueriesContext(connection) as queries:
            self.assertTrue(ensure_ledger_current(self.user))
        operations = {operation for operation, _sql in counted_writes(queries.captured_queries)}
        self.assertIn('INSERT banking_bankmovement', operations)
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).synced_on, TODAY)

    def test_later_day_changes_a_derived_invoice_status(self):
        # The later-day pass needs a day on which synchronization changes a
        # derived value, not only the recorded date.
        invoice = CardInvoice.objects.get(card=self.card, reference_month=date(2026, 11, 1))
        self.assertEqual((invoice.due_date, invoice.status), (date(2026, 11, 17), CardInvoice.Status.SCHEDULED))
        with patch('django.utils.timezone.now', return_value=LATER):
            self.assertEqual(clock.today(), date(2026, 11, 17))
            self.assertTrue(ensure_ledger_current(self.user))
            invoice.refresh_from_db()
            self.assertEqual(invoice.status, CardInvoice.Status.PAID)
            self.assertFalse(ensure_ledger_current(self.user))

    def test_inventory_requests_every_named_route(self):
        routes = self.routes()
        requested = {item.name for item in routes}
        labels = [item.label for item in routes]
        self.assertEqual(sorted(named_routes() - requested - EXCLUDED_ROUTES.keys()), [],
                         'Add a request to GetWriteAuditTests.routes or an EXCLUDED_ROUTES entry.')
        self.assertEqual(sorted(requested - named_routes()), [])
        self.assertEqual(sorted(requested & EXCLUDED_ROUTES.keys()), [])
        self.assertEqual(len(labels), len(set(labels)), 'Route labels must be unique.')
        for allowlist in (WRITING_ROUTES, LATER_DAY_FIRST_GET, LATER_DAY_SECOND_GET):
            self.assertEqual(sorted(allowlist.keys() - set(labels)), [], 'Allowlist entries must name a route label.')

    def test_get_routes_write_only_as_allowlisted(self):
        writers, failed = {}, set()
        for item in self.routes():
            with self.subTest(route=item.label):
                failed.add(item.label)
                statements, status = self.request(item)
                if statements:
                    writers[item.label] = statements
                self.assertEqual(status, item.status, f'{item.label} must answer {item.status} to measure its writes.')
                failed.discard(item.label)
        self.assert_writers(writers, failed, WRITING_ROUTES, 'WRITING_ROUTES')

    def test_later_day_first_get_synchronizes_once(self):
        first_writers, second_writers, failed = {}, {}, set()
        with patch('django.utils.timezone.now', return_value=LATER):
            later = clock.today()
            self.assertGreater(later, TODAY)
            # The session of setUp expires before LATER (two weeks by default).
            self.client.force_login(self.user)
            for item in self.routes(later):
                with self.subTest(route=item.label):
                    failed.add(item.label)
                    (first, first_status, first_syncs), (second, second_status, second_syncs) = (
                        self.later_day_requests(item))
                    if first:
                        first_writers[item.label] = first
                    if second:
                        second_writers[item.label] = second
                    for status in (first_status, second_status):
                        self.assertEqual(status, item.status,
                                         f'{item.label} must answer {item.status} to measure its writes.')
                    # Writes alone do not show the daily check: a repeated
                    # synchronization of the same day writes nothing.
                    expected = 1 if item.label in LEDGER_SYNC_ROUTES else 0
                    self.assertEqual((first_syncs, second_syncs), (expected, 0),
                                     f'{item.label}: synchronizations of the first and second GET of the day.')
                    failed.discard(item.label)
        self.assert_writers(first_writers, failed, LATER_DAY_FIRST_GET, 'LATER_DAY_FIRST_GET')
        self.assert_writers(second_writers, failed, LATER_DAY_SECOND_GET, 'LATER_DAY_SECOND_GET')
