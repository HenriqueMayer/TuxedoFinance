#!/usr/bin/env python3
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Measure full Django reads and ledger sync using disposable synthetic data."""
import argparse
from copy import deepcopy
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import secrets
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc

if __package__:
    from .docker_smoke import isolated_environment
else:
    from docker_smoke import isolated_environment

ROOT = Path(__file__).resolve().parent.parent
OPERATIONS = ('sync', 'dashboard', 'reports', 'monthly_partial', 'charts_partial', 'daily_mutation',
              'cash_capture', 'cash_plan')


def benchmark_environment(directory, time_zone=None):
    """Never inherit an installation database, environment file or signing key.

    The installation's TUXEDO_TIME_ZONE is not inherited either. ``time_zone``
    sets it explicitly: an A/B comparison with an archive whose calendar is
    UTC uses ``UTC``, so both fixtures start from the same date. An archive
    without the setting ignores the variable.
    """
    environment = dict(isolated_environment(), TUXEDO_DATA_DIR=str(directory),
                       TUXEDO_ENV_FILE=str(Path(directory) / '.env'),
                       SECRET_KEY=secrets.token_urlsafe(48), DEBUG='True', HTTPS='False',
                       ALLOW_SIGNUPS='False', ALLOWED_HOSTS='testserver', LOG_LEVEL='ERROR',
                       DJANGO_SETTINGS_MODULE='core.settings', PYTHONDONTWRITEBYTECODE='1')
    if time_zone:
        environment['TUXEDO_TIME_ZONE'] = time_zone
    return environment


def measure(count, samples, operations=None, time_zone=None):
    """Own a fresh installation, even when called without the CLI launcher."""
    from django.conf import settings

    if settings.configured:
        raise RuntimeError('Run the benchmark in a fresh process, outside an existing Django installation.')
    with tempfile.TemporaryDirectory(prefix='tuxedo-report-benchmark-') as directory:
        (Path(directory) / '.env').touch()
        environment = benchmark_environment(directory, time_zone)
        # Direct callers have the same isolation as CLI subprocesses: updating
        # alone would retain removed installation/private-directory settings.
        os.environ.clear()
        os.environ.update(environment)
        try:
            _measure(count, samples, Path(directory), operations)
        finally:
            from django.db import connections
            connections.close_all()


def _measure(count, samples, directory, operations=None):
    import platform
    import sqlite3
    import warnings
    from datetime import date, timedelta
    from decimal import Decimal

    import django
    django.setup()
    from django.conf import settings
    if Path(settings.DATABASES['default']['NAME']).resolve() != directory / 'db.sqlite3':
        raise RuntimeError('The benchmark database must belong to its disposable directory.')
    from django.contrib.auth import get_user_model
    from django.core.management import call_command
    from django.db import connection, transaction
    from django.test import Client
    from django.utils import timezone

    from banking.models import Bank, BankAccount, BankMovement, CreditCard
    from categories.models import Category
    from transactions.models import Transaction
    from transactions.services import sync_user_ledger
    from sandbox.cash_flow import capture_snapshot
    from core.assets import frontend_revision

    call_command('migrate', verbosity=0, interactive=False)
    today = timezone.localdate()
    start = date(today.year - 5, today.month, 1)
    span = (today - start).days + 1
    user = get_user_model().objects.create_user('synthetic-benchmark')
    bank = Bank.objects.create(user=user, name='Synthetic bank')
    account = BankAccount.objects.create(user=user, bank=bank, name='Synthetic cash', currency='BRL',
                                         opening_balance=Decimal('1000000'), opening_date=start)
    card = CreditCard.objects.create(user=user, account=account, name='Synthetic card',
                                     closing_day=20, due_day=28)
    category = Category.objects.filter(user=user).first()
    daily_category = Category.objects.create(user=user, name='Synthetic daily expenses', transaction_type='EXPENSE')
    records = []
    for index in range(count):
        fixed = index < min(12, count)
        credit = not fixed and index % 10 == 0
        records.append(Transaction(user=user, title=f'Synthetic expense {index}',
                                   amount=Decimal('10.01'), transaction_type='EXPENSE', category=category,
                                   date=start if fixed else start + timedelta(days=index % span),
                                   is_fixed=fixed, installments=6 if credit else 1,
                                   payment_channel='CREDIT_CARD' if credit else 'ACCOUNT',
                                   bank_account=None if credit else account, credit_card=card if credit else None))
    Transaction.objects.bulk_create(records, batch_size=500)
    del records
    seed_start = time.perf_counter()
    sync_user_ledger(user)
    initial_sync_ms = (time.perf_counter() - seed_start) * 1000
    client = Client()
    client.force_login(user)
    client.defaults.update(HTTP_X_TUXEDO_ASSETS=frontend_revision(), HTTP_X_TUXEDO_SHELL='private')

    def read(path, **headers):
        with warnings.catch_warnings():
            warnings.filterwarnings('ignore', message='No directory at: .*staticfiles/')
            response = client.get(path, **headers)
        if response.status_code != 200:
            raise RuntimeError(f'{path} returned {response.status_code}')
        return response

    def daily_mutation():
        # Exercise the ordinary validated POST and its ledger synchronization,
        # then roll back only this synthetic sample. Each repeat starts from
        # exactly the same fixture instead of growing the benchmark history.
        cookies = deepcopy(client.cookies)
        try:
            with transaction.atomic():
                response = client.post('/transactions/create/', {
                    'title': 'Synthetic daily entry', 'amount': '10.01',
                    'transaction_type': 'EXPENSE', 'payment_channel': 'ACCOUNT',
                    'bank_account': account.pk, 'category': daily_category.pk,
                    'date': today.isoformat(),
                })
                if response.status_code != 302:
                    raise RuntimeError(f'Daily transaction POST returned {response.status_code}')
                transaction.set_rollback(True)
        finally:
            # Success-message cookies otherwise accumulate despite DB rollback.
            client.cookies = cookies

    def cash_plan():
        # A new plan captures read-only sources. Any capture bookkeeping is
        # rolled back so every sample starts from the same synthetic fixture.
        cookies = deepcopy(client.cookies)
        try:
            with transaction.atomic():
                read('/planning/?new=1')
                transaction.set_rollback(True)
        finally:
            client.cookies = cookies

    def profile(operation, label):
        print(f'  {label}: warm timing, query capture, allocation sample', file=sys.stderr, flush=True)
        operation()  # Warm templates, Python imports and filesystem caches.
        elapsed = []
        for _ in range(samples):
            started = time.perf_counter()
            operation()
            elapsed.append((time.perf_counter() - started) * 1000)
        captured = []
        def record(execute, sql, params, many, context):
            # Client requests reset Django's DEBUG query log; an execution
            # wrapper also avoids its bounded deque dropping older entries.
            captured.append(sql.lstrip().split(None, 1)[0].upper())
            return execute(sql, params, many, context)
        with connection.execute_wrapper(record):
            operation()
        writes = sum(verb in {'INSERT', 'UPDATE', 'DELETE'} for verb in captured)
        tracemalloc.start()
        try:
            operation()
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
        return {'samples': samples, 'median_ms': round(statistics.median(elapsed), 3),
                'p95_ms': round(sorted(elapsed)[math.ceil(samples * .95) - 1], 3),
                'queries': len(captured), 'writes': writes,
                'peak_python_mib': round(peak / 1024 ** 2, 3)}

    operations = OPERATIONS if operations is None else operations
    actions = {
        'sync': lambda: sync_user_ledger(user),
        'dashboard': lambda: read('/dashboard/'),
        'reports': lambda: read('/analytics/'),
        'monthly_partial': lambda: read('/analytics/', HTTP_HX_REQUEST='true', HTTP_HX_TARGET='finance-monthly-analysis'),
        'charts_partial': lambda: read('/analytics/', HTTP_HX_REQUEST='true', HTTP_HX_TARGET='reports-charts'),
        'daily_mutation': daily_mutation,
        'cash_capture': lambda: capture_snapshot(user, today),
        'cash_plan': cash_plan,
    }
    report = {
        'transactions': count,
        'movements': BankMovement.objects.filter(user=user).count(),
        'initial_sync_ms': round(initial_sync_ms, 3),
        **{name: profile(actions[name], name) for name in operations},
        'environment': {'python': platform.python_version(), 'django': django.get_version(),
                        'sqlite': sqlite3.sqlite_version, 'platform': platform.platform(),
                        'as_of': today.isoformat(), 'time_zone': settings.TIME_ZONE, 'debug': True},
    }
    connection.close()
    print(json.dumps(report))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--counts', nargs='+', type=int, default=[0, 1000, 10000])
    parser.add_argument('--samples', type=int, default=20)
    parser.add_argument('--operations', nargs='+', choices=OPERATIONS, default=list(OPERATIONS))
    parser.add_argument('--output', type=Path, help='Optional JSON result; creates the parent directory if needed.')
    parser.add_argument('--source-revision', help='Exact archived revision when the source tree has no .git directory.')
    parser.add_argument('--time-zone', help='TUXEDO_TIME_ZONE of the synthetic installation, for example UTC to compare '
                                            'with an archive from before the setting. Default: the application default.')
    args = parser.parse_args(argv)
    if args.samples < 3 or any(count < 0 for count in args.counts):
        parser.error('Use at least 3 samples and nonnegative record counts.')
    reports = []
    for count in args.counts:
        print(f'Measuring {count} synthetic transactions ({args.samples} warm samples)...', file=sys.stderr, flush=True)
        worker = ('from scripts.benchmark_reporting import measure; import sys; '
                  'measure(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3].split(","), sys.argv[4] or None)')
        result = subprocess.run([sys.executable, '-B', '-c', worker, str(count), str(args.samples), ','.join(args.operations),
                                 args.time_zone or ''],
                                cwd=ROOT, env=isolated_environment(),
                                check=True, stdout=subprocess.PIPE, text=True)
        reports.append(json.loads(result.stdout))
    revision = args.source_revision or subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()
    dirty = None if args.source_revision else bool(subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip())
    report = {'revision': revision, 'working_tree_dirty': dirty, 'cases': reports, 'operations': args.operations,
              'harness_sha256': sha256(Path(__file__).read_bytes()).hexdigest(),
              'method': 'Five years of synthetic BRL expenses: up to 12 fixed recurrences, '
                        '10% of remaining sources in six credit installments, one bank account. '
                        'Full authenticated Django test-client GETs include template rendering and the page-load ledger '
                        'synchronization of the measured revision: a full reconciliation on every GET before the daily '
                        'ledger state (2.0.0 plan, R3 step A), one state check for a current ledger after it. '
                        'Partial requests target the monthly or charts island with current asset/shell headers. '
                        'The daily mutation uses the ordinary transaction POST; its outer synthetic transaction '
                        'is rolled back and client cookies restored after each sample so source counts remain fixed. '
                        'Timing excludes seeding, initial sync, SQL capture and tracemalloc; each fixture uses a new process/database. '
                        'Memory is peak Python allocation for a separate warm call, not process RSS. '
                        'An explicit source_revision denotes an immutable git archive instrumented with this harness; '
                        'working_tree_dirty is then not applicable. '
                        'This is not an HTTP, browser, concurrency, cold-cache or production benchmark.'}
    encoded = json.dumps(report, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded)
        print(f'Report written to {args.output}', file=sys.stderr)
    else:
        print(encoded, end='')


if __name__ == '__main__':
    main()
