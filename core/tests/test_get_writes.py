# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""SQL writes issued by authenticated page GETs (2.0.0 plan, R3).

Release 2.0.0 removes writes from page loads
(docs/v2/architecture.md#r3-page-loads-without-writes). This audit sends a GET
to every named route of the financial workspaces and settings and records the
routes that issue INSERT, UPDATE or DELETE statements. Each pass has an
allowlist of the routes that may write, with the reason. A pass fails when a
route writes without an entry and when an entry no longer writes. POST-only
routes are requested too and must refuse the GET with 405.

Since R3 step B (packages 2.3a and 2.3b), every page load that reads the
derived ledger calls ``transactions.services.read_ledger_state``, which never
writes: invoice status and outstanding amounts are calculated when a page is
read, Home and Analytics stop forward navigation at the stored coverage, and
writes, sign-in and ``migrate`` synchronize the ledger
(``transactions.ledger_state``). Package 4.5 removed the last page that wrote
on GET, the old cash workspace that stored a private capture, so every
allowlist below is empty.

Method:

* One synthetic owner has data for every route. The fixture is built and
  synchronized under a fixed clock on ``TODAY``, the financial date of
  ``NOW`` (``core.clock.local_date``). Its ledger is then current.
* A spy on ``transactions.services._sync_user_ledger``, which every
  ``sync_user_ledger`` call runs, counts the synchronizations of each GET,
  also of a view that calls ``sync_user_ledger`` directly. No GET or HEAD may
  synchronize.
* Same-day pass (``WRITING_ROUTES``): before each GET, a new source
  transaction is inserted through the ORM without synchronization. Its
  ``post_save`` receiver marks the ledger stale. ``TestCase`` never runs the
  on-commit synchronization, so a page load sees the stale state.
* HEAD pass (``HEAD_WRITING_ROUTES``): the same change, then a HEAD request.
  A view that refuses HEAD answers 405.
* Later-day pass: the clock moves to ``LATER``, a later financial day in a
  later month, so the horizon of the synchronization no longer reaches
  ``projection_horizon(LATER)``. On it, the automatic card's 2026-11 invoice
  (due 2026-11-17) changes from Scheduled to Paid. No source is inserted and
  nobody signs in again: the session of ``setUp`` stays valid
  (``SESSION_COOKIE_AGE``), because a sign-in would synchronize. Each route
  gets two GETs in one savepoint. The first GET of the day may write only for
  ``LATER_DAY_FIRST_GET`` routes and the second GET only for
  ``LATER_DAY_SECOND_GET`` routes.
* Outdated-rules pass (``OUTDATED_RULES_ROUTES``): the state records the
  previous ``LEDGER_RULES_VERSION``.
* Each request, or pair of requests, runs in a savepoint that is rolled back,
  so every route starts from the same state.
* ``connection.execute_wrapper`` records each statement
  (``recorded_statements``), so the size limit of ``connection.queries_log``
  cannot hide a write. Writes to ``django_session`` and the
  ``auth_user.last_login`` update are ignored. Writes to every other table
  count.

Limits:

* The passes cover one owner, its named routes, one later day and one ORM
  change. They do not show which derived rows each route reads.
* The owner has a ``UserPreference``, as after signup. ``UserPreference.for_user``
  uses ``get_or_create``, so the first GET of a user without a preference (for
  example one created with ``createsuperuser``) inserts that row. This audit
  does not record that conditional write.
"""
import json
import re
from collections import Counter
from copy import deepcopy
from contextlib import contextmanager, nullcontext
from datetime import date, datetime, timezone as dt_timezone
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.urls import URLResolver, get_resolver, reverse

from accounts.models import UserPreference
from assistant.models import Conversation
from banking.credits import save_invoice_credit
from banking.reconciliation import difference, record_adjustment, save_checkpoint
from core import clock
from banking.models import (
    Bank, BankAccount, CardInvoice, CardInvoiceCredit, CreditCard, DebitCard,
    ExchangeRate, InvoicePayment, LoyaltyEntry, LoyaltyProgram,
)
from banking.services import create_reward_redemption, create_transfer
from banking.settlements import attach_invoice_states, save_invoice_payment
from categories.models import Category
from dashboard.selection import attach_details
from ingestion.services import confirm_batch, decision_digest, map_csv_batch, save_review, stage_statement
from ingestion.tests.samples import MAPPING
from investments.models import Asset, Investment, InvestmentProduct, PriceObservation
from investments.services import sync_investment_ledger
from planning.models import CategoryBudget, FinancialGoal, GoalAllocation
from planning.cash_engine import calculate_cash_flow, capture_snapshot
from planning.services import save_allocation, save_budget
from sandbox.models import ScenarioDraft
from transactions.commitments import adjust_occurrence, change_amount_from, set_confirmation
from transactions.models import LedgerSyncState, Transaction
from transactions.projection import projection_horizon
from transactions.services import LEDGER_RULES_VERSION, _sync_user_ledger, ensure_ledger_current, sync_user_ledger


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
# R3 has no exception left: package 4.5 removed the old Plan cash workspace,
# which stored a private capture on every GET. Next months captures again on
# each request, in memory (decision D4-08). Add an entry only for a
# documented exception.
#
# Same-day pass: a GET after an ORM change of a ledger input.
WRITING_ROUTES = {}

# HEAD pass.
HEAD_WRITING_ROUTES = {}

# Later-day pass, first and second GET of the day. Page loads do not
# synchronize on a later day either.
LATER_DAY_FIRST_GET = {}
LATER_DAY_SECOND_GET = {}

# Outdated-rules pass: the state records the previous LEDGER_RULES_VERSION.
OUTDATED_RULES_ROUTES = {}

# The payload fixtures of package 4.2 (sandbox/tests/data/scenarios/): one
# saved draft of each kind.
SCENARIO_FIXTURES = Path(__file__).resolve().parents[2] / 'sandbox' / 'tests' / 'data' / 'scenarios'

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


@contextmanager
def recorded_statements():
    """Yield a list that receives the SQL of each statement that ``connection`` executes.

    ``connection.execute_wrapper`` sees each ``execute`` and ``executemany``
    call. ``CaptureQueriesContext`` is not used: it slices
    ``connection.queries_log``, which keeps at most
    ``connection.queries_limit`` entries, so a full log gives an empty capture.
    """
    statements = []

    def record(execute, sql, params, many, context):
        statements.append(sql)
        return execute(sql, params, many, context)

    with connection.execute_wrapper(record):
        yield statements


def counted_writes(statements):
    """Return ``(operation, sql)`` for each write statement that the audit counts.

    ``statements`` is the SQL of ``recorded_statements``, with placeholders.
    An operation is ``"INSERT banking_bankmovement"``, for example. A write
    whose table cannot be parsed still counts.
    """
    counted = []
    for sql in statements:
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


# The session of setUp must stay valid on LATER, 28 days after NOW; the
# default age is two weeks. A new sign-in would synchronize as of LATER.
@override_settings(SESSION_COOKIE_AGE=60 * 24 * 60 * 60)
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
        cls.conversation = Conversation.objects.create(user=cls.user, title='Audit conversation')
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
        cls.create_checkpoints()
        cls.create_commitments()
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
        cls.salary = cls.source('Salary', '6000.00', 'ACCOUNT', transaction_type='INCOME', category=cls.income,
                                date=date(2026, 1, 5), is_fixed=True)
        cls.rent = cls.source('Rent', '1800.00', 'PIX', date=date(2026, 1, 8), is_fixed=True)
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
    def create_checkpoints(cls):
        # One balance check with a confirmed adjustment and one with an open difference.
        cls.checkpoint = save_checkpoint(user=cls.user, account=cls.account, date=date(2026, 10, 15),
                                         statement_balance=Decimal('100.00'))
        record_adjustment(user=cls.user, checkpoint_id=cls.checkpoint.pk,
                          expected_difference=difference(cls.checkpoint))
        cls.open_checkpoint = save_checkpoint(user=cls.user, account=cls.account, date=date(2026, 10, 18),
                                              statement_balance=Decimal('50.00'), note='Audit check')

    @classmethod
    def create_commitments(cls):
        # R4 rows: an amount change and an adjusted month of the rent, and a
        # salary that asks for confirmation from 2026-10 (one awaiting month).
        change_amount_from(cls.rent, date(2026, 6, 1), Decimal('1900.00'), user=cls.user, synchronize=False)
        adjust_occurrence(cls.rent, date(2026, 9, 1), user=cls.user, amount=Decimal('1950.00'), synchronize=False)
        set_confirmation(cls.salary, True, date(2026, 10, 1), user=cls.user, synchronize=False)

    @classmethod
    def save_drafts(cls):
        # The calculators no longer save (decisions D4-11 and D4-12), so the
        # drafts come from the payload fixtures of package 4.2. The cash plan
        # fixture is bound to this owner: its snapshot is a capture of this
        # owner, and its what-ifs refer to no source of the fixture owner.
        def fixture(name):
            return json.loads((SCENARIO_FIXTURES / f'{name}.json').read_text(encoding='utf-8'))

        for name in ('budget_s1_c2_reference_month', 'yield_s1_c1_overrides'):
            draft = fixture(name)
            ScenarioDraft.objects.create(user=cls.user, kind=draft['kind'], name=f"Audit {draft['name']}",
                                         payload=draft['payload'])
        cash = fixture('cash_flow_s1_c1_start_month')
        snapshot = capture_snapshot(cls.user, TODAY)
        adjustments = deepcopy(cash['payload']['adjustments'])
        adjustments['excluded_source_keys'] = []
        for group in ('incomes', 'expenses', 'reserves'):
            for entry in adjustments[group]:
                entry['date'] = '2026-10-25'
                entry.pop('replace_source_keys', None)
        inputs = {**cash['payload']['inputs'], 'accounts': [str(pk) for pk in snapshot['account_ids']],
                  'cutoff': [TODAY.isoformat()], 'months': [str(snapshot['months'])], 'name': ['Audit cash plan']}
        result = calculate_cash_flow(snapshot, adjustments)
        ScenarioDraft.objects.create(user=cls.user, kind=ScenarioDraft.Kind.CASH_FLOW, name='Audit cash plan',
                                     payload={**cash['payload'], 'inputs': inputs, 'snapshot': snapshot,
                                              'adjustments': adjustments, 'complete': result['complete']})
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
            route('assistant:settings'),
            route('assistant:conversations'),
            route('assistant:conversation', self.conversation.pk),
            route('assistant:new', status=POST_ONLY),
            route('assistant:send', self.conversation.pk, status=POST_ONLY),
            route('assistant:stop', self.conversation.pk, status=POST_ONLY),
            route('assistant:rename', self.conversation.pk, status=POST_ONLY),
            route('assistant:delete', self.conversation.pk, status=POST_ONLY),
            route('assistant:export', self.conversation.pk, status=POST_ONLY),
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
            route('analytics:index', variant='basis statement', query={'basis': 'statement'}),
            route('analytics:index', variant='HTMX reports-charts', headers=htmx('reports-charts')),
            route('analytics:index', variant='HTMX finance-monthly-analysis', headers=htmx('finance-monthly-analysis')),
            route('analytics:investments'),
            route('analytics:investments', variant='HTMX investments-charts', headers=htmx('investments-charts')),
            # Transactions and categories.
            route('transactions:list'),
            route('transactions:export'),
            route('transactions:review'),
            route('transactions:review', variant='filtered', query={'kind': 'priceincrease', 'reviewed': '1'}),
            route('transactions:review', variant='count', query={'part': 'count'}),
            route('transactions:review_decision', status=POST_ONLY),
            route('transactions:review_settings'),
            route('transactions:create'),
            route('transactions:update', self.purchase.pk),
            route('transactions:duplicate', self.purchase.pk),
            route('transactions:effect', self.installment.pk),
            route('transactions:split', self.purchase.pk),
            route('transactions:delete', self.purchase.pk),
            route('transactions:schedule', self.rent.pk),
            route('transactions:schedule_amount', self.rent.pk),
            route('transactions:schedule_amount_remove', self.rent.pk, '2026-06', status=POST_ONLY),
            route('transactions:occurrence_skip', self.rent.pk, '2026-09'),
            route('transactions:occurrence_adjust', self.rent.pk, '2026-09'),
            route('transactions:occurrence_confirm', self.salary.pk, '2026-10'),
            route('transactions:occurrence_restore', self.rent.pk, '2026-09', status=POST_ONLY),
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
            route('banking:account_reconciliation', self.account.pk),
            route('banking:checkpoint_create', self.account.pk),
            route('banking:checkpoint_update', self.checkpoint.pk),
            route('banking:checkpoint_delete', self.checkpoint.pk),
            route('banking:checkpoint_adjustment', self.open_checkpoint.pk),
            route('banking:checkpoint_adjustment', self.checkpoint.pk, variant='already adjusted',
                  status=REDIRECT),
            route('banking:checkpoint_adjustment_remove', self.checkpoint.pk),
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
            # The old Simulations routes redirect (package 4.5, decision D4-13).
            route('sandbox:index', status=REDIRECT),
            route('sandbox:simulation', status=REDIRECT),
            route('sandbox:drafts', status=REDIRECT),
            route('sandbox:compare', query=drafts, status=REDIRECT),
            route('sandbox:draft_detail', self.cash_draft.pk, status=REDIRECT),
            route('sandbox:draft_duplicate', self.budget_draft.pk, status=REDIRECT),
            route('sandbox:draft_delete', self.budget_draft.pk, status=REDIRECT),
            route('planning:index'),
            route('planning:index', variant='new plan', query={'new': '1'}),
            route('planning:index', variant='past month', query={'month': '2026-09'}),
            route('planning:index', variant='future month', query={'month': '2026-12'}),
            route('planning:edit'),
            route('planning:attention_settings'),
            route('planning:attention_review', status=POST_ONLY),
            route('planning:cash_draft', self.cash_draft.pk, status=REDIRECT),
            route('planning:tools', status=REDIRECT),
            route('planning:budgets', status=REDIRECT),
            route('planning:budget_create', status=REDIRECT),
            route('planning:budget_update', self.budget.pk, status=REDIRECT),
            route('planning:budget_delete', self.budget.pk, status=REDIRECT),
            route('planning:budget_copy', status=REDIRECT),
            route('planning:goals'),
            route('planning:goal_create'),
            route('planning:goal_detail', self.goal.pk),
            route('planning:goal_update', self.goal.pk),
            route('planning:goal_archive', self.goal.pk, status=POST_ONLY),
            route('planning:goal_reserve_now', self.goal.pk, status=REDIRECT),
            route('planning:allocation_create', self.goal.pk),
            route('planning:allocation_create', self.goal.pk, variant='reserve now',
                  query={'reserve_month': '2026-10', 'amount': '600.00', 'source': f'account:{self.savings.pk}'}),
            route('planning:allocation_update', self.goal.pk, self.allocation.pk),
            route('planning:allocation_delete', self.allocation.pk, status=POST_ONLY),
            route('planning:signals', status=REDIRECT),
            route('planning:signals_settings', status=REDIRECT),
            route('planning:signal_decision', status=REDIRECT),
            route('planning:months'),
            route('planning:months', variant='calculator link',
                  query={'income_amount': '6500.00', 'income_date': '2026-12-01'}),
            route('planning:scenarios'),
            route('planning:scenario_detail', self.cash_draft.pk, variant='what-if scenario'),
            route('planning:scenario_detail', self.budget_draft.pk, variant='salary archive'),
            route('planning:scenario_detail', self.yield_draft.pk, variant='yield archive'),
            route('planning:scenario_compare', self.cash_draft.pk),
            route('planning:scenario_delete', self.cash_draft.pk),
            route('planning:salary'),
            route('planning:yield'),
            route('planning:yield', variant='goal', query={'goal': self.goal.pk}),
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

    def get(self, item, method='get'):
        """Send one request with ``method`` (GET by default); return its counted writes, status and synchronizations.

        For a POST, ``item.query`` is the form data.

        sync_user_ledger looks up _sync_user_ledger in its module at call
        time, so the spy counts every synchronization of the page load: through
        ensure_ledger_current and through a direct sync_user_ledger import.
        """
        gates = override_settings(REVIEWED_FEATURES=item.features) if item.features is not None else nullcontext()
        with gates, patch('transactions.services._sync_user_ledger', wraps=_sync_user_ledger) as synchronization:
            with recorded_statements() as statements:
                response = getattr(self.client, method)(reverse(item.name, args=item.args), item.query or {},
                                                        headers=item.headers or {})
        return counted_writes(statements), response.status_code, synchronization.call_count

    def request(self, item, change=None, method='get'):
        """Return the counted writes, the status and the synchronizations of one request after a change.

        The default change is an ORM source insert (``make_ledger_stale``).
        """
        with transaction.atomic():
            (change or self.make_ledger_stale)()
            result = self.get(item, method)
            transaction.set_rollback(True)
        return result

    def make_rules_outdated(self):
        LedgerSyncState.objects.filter(user=self.user).update(rules_version=LEDGER_RULES_VERSION - 1)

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
            problems.append(f'These routes write but have no {name} entry:\n'
                            + '\n'.join(describe(label, writers[label]) for label in unexpected))
        if obsolete:
            problems.append(f'These routes no longer write. Remove them from {name}:\n'
                            + '\n'.join(f'  {label}' for label in obsolete))
        if problems:
            self.fail('\n\n'.join(problems))

    def test_fixture_is_synchronized_and_an_orm_source_makes_it_stale(self):
        with recorded_statements() as statements:
            self.assertFalse(ensure_ledger_current(self.user))
            sync_user_ledger(self.user)
        self.assertEqual(counted_writes(statements), [])
        self.make_ledger_stale()
        self.assertIsNone(LedgerSyncState.objects.get(user=self.user).synced_on)
        with recorded_statements() as statements:
            self.assertTrue(ensure_ledger_current(self.user))
        operations = {operation for operation, _sql in counted_writes(statements)}
        self.assertIn('INSERT banking_bankmovement', operations)
        self.assertEqual(LedgerSyncState.objects.get(user=self.user).synced_on, TODAY)

    def test_a_full_query_log_hides_no_write(self):
        # connection.queries_log keeps at most connection.queries_limit
        # entries. A long pass can fill it, and the audit must still see the
        # writes of each request. No GET writes any more, so a writing POST
        # (archive a goal) is the reference.
        archive = route('planning:goal_archive', self.goal.pk, status=REDIRECT)
        expected = {operation for operation, _sql in self.request(archive, method='post')[0]}
        self.assertIn('UPDATE planning_financialgoal', expected)
        self.addCleanup(connection.queries_log.clear)
        connection.queries_log.extend({'sql': 'SELECT 1', 'time': '0.000'} for _ in range(connection.queries_limit))
        statements, status, _synchronizations = self.request(archive, method='post')
        self.assertEqual(status, REDIRECT)
        self.assertEqual({operation for operation, _sql in statements}, expected)

    def test_later_day_invoice_status_is_calculated_without_a_write(self):
        # On LATER the automatic 2026-11 invoice is due, so its status changes.
        # The page calculates it; the stored cache keeps the synchronized value.
        invoice = CardInvoice.objects.get(card=self.card, reference_month=date(2026, 11, 1))
        self.assertEqual((invoice.due_date, invoice.status), (date(2026, 11, 17), CardInvoice.Status.SCHEDULED))
        detail = route('banking:invoice_detail', invoice.pk)
        statements, status, synchronizations = self.get(detail)
        self.assertEqual((statements, status, synchronizations), ([], 200, 0))
        self.assertEqual(self.client.get(reverse('banking:invoice_detail', args=[invoice.pk]))
                         .context['invoice'].status_label, 'Scheduled')
        with patch('django.utils.timezone.now', return_value=LATER):
            self.assertEqual(clock.today(), date(2026, 11, 17))
            statements, status, synchronizations = self.get(detail)
            self.assertEqual((statements, status, synchronizations), ([], 200, 0))
            response = self.client.get(reverse('banking:invoice_detail', args=[invoice.pk]))
            self.assertEqual(response.context['invoice'].status_label, 'Paid')
            self.assertContains(response, '<span class="status-badge">Paid</span>', html=True)
        invoice.refresh_from_db()
        self.assertEqual(invoice.status, CardInvoice.Status.SCHEDULED)

    def test_calculated_invoice_states_equal_the_cache_after_a_synchronization_of_the_same_day(self):
        for moment in (NOW, LATER):
            with self.subTest(moment=moment), transaction.atomic(), patch(
                    'django.utils.timezone.now', return_value=moment):
                sync_user_ledger(self.user)
                invoices = attach_invoice_states(CardInvoice.objects.filter(user=self.user).select_related('card'))
                self.assertGreaterEqual(len(invoices), 2)
                self.assertTrue(any(invoice.manual_settlement for invoice in invoices))
                self.assertEqual([(invoice.pk, invoice.current_status, invoice.current_state.paid_at,
                                   invoice.current_state.manual_settlement) for invoice in invoices],
                                 [(invoice.pk, invoice.status, invoice.paid_at, invoice.manual_settlement)
                                  for invoice in invoices])
                transaction.set_rollback(True)

    def test_inventory_requests_every_named_route(self):
        routes = self.routes()
        requested = {item.name for item in routes}
        labels = [item.label for item in routes]
        self.assertEqual(sorted(named_routes() - requested - EXCLUDED_ROUTES.keys()), [],
                         'Add a request to GetWriteAuditTests.routes or an EXCLUDED_ROUTES entry.')
        self.assertEqual(sorted(requested - named_routes()), [])
        self.assertEqual(sorted(requested & EXCLUDED_ROUTES.keys()), [])
        self.assertEqual(len(labels), len(set(labels)), 'Route labels must be unique.')
        for allowlist in (WRITING_ROUTES, HEAD_WRITING_ROUTES, LATER_DAY_FIRST_GET, LATER_DAY_SECOND_GET,
                          OUTDATED_RULES_ROUTES):
            self.assertEqual(sorted(allowlist.keys() - set(labels)), [], 'Allowlist entries must name a route label.')

    def test_get_routes_write_only_as_allowlisted(self):
        self.assert_pass(self.make_ledger_stale, WRITING_ROUTES, 'WRITING_ROUTES')

    def test_get_routes_with_outdated_rules_write_only_as_allowlisted(self):
        self.assert_pass(self.make_rules_outdated, OUTDATED_RULES_ROUTES, 'OUTDATED_RULES_ROUTES')

    def test_head_routes_write_only_as_allowlisted(self):
        self.assert_pass(self.make_ledger_stale, HEAD_WRITING_ROUTES, 'HEAD_WRITING_ROUTES', method='head')

    def assert_pass(self, change, allowlist, name, method='get'):
        """Send each request after ``change``; compare the writers and check that none synchronizes.

        A HEAD request may also answer 405, when its view accepts only GET
        and POST; then it does nothing.
        """
        writers, failed = {}, set()
        for item in self.routes():
            with self.subTest(route=item.label):
                failed.add(item.label)
                statements, status, synchronizations = self.request(item, change, method)
                if statements:
                    writers[item.label] = statements
                expected_status = {item.status, POST_ONLY} if method == 'head' else {item.status}
                self.assertIn(status, expected_status, f'{item.label} must answer {item.status} to measure its writes.')
                self.assertEqual(synchronizations, 0, f'{item.label}: synchronizations of the {method.upper()}.')
                failed.discard(item.label)
        self.assert_writers(writers, failed, allowlist, name)

    def test_later_day_gets_never_synchronize(self):
        first_writers, second_writers, failed = {}, {}, set()
        with patch('django.utils.timezone.now', return_value=LATER):
            later = clock.today()
            self.assertGreater(later, TODAY)
            # A later month: the stored horizon no longer reaches the horizon
            # of LATER, so only a non-GET trigger would synchronize.
            self.assertLess(LedgerSyncState.objects.get(user=self.user).horizon_end, projection_horizon(later))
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
                    # Writes alone do not show a synchronization: a repeated
                    # synchronization of the same day writes nothing.
                    self.assertEqual((first_syncs, second_syncs), (0, 0),
                                     f'{item.label}: synchronizations of the first and second GET of the day.')
                    failed.discard(item.label)
        self.assert_writers(first_writers, failed, LATER_DAY_FIRST_GET, 'LATER_DAY_FIRST_GET')
        self.assert_writers(second_writers, failed, LATER_DAY_SECOND_GET, 'LATER_DAY_SECOND_GET')
