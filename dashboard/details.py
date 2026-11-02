# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Read-only composition of the exact financial window represented by a chart.

A chart token (``dashboard.selection.attach_details``) names a scope, a
series and the months of one chart mark. The composition lists the records
that make up that amount. Spending scopes read the occurrences of the token
basis (``queries.types.Basis``) through the ``FinanceReader`` of the request:
the records filed in the same basis month, with the same realized cutoff, as
the chart amount. A token without ``basis`` comes from a page before package
2.2, which counted on the statement basis.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal
from urllib.parse import urlencode

from django.contrib.auth.decorators import login_required
from django.core import signing
from django.http import JsonResponse
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET
from django.views.decorators.cache import never_cache

from accounts.models import UserPreference
from banking.services import MissingExchangeRate
from dashboard.services import _reader, add_months, get_ledger_snapshot
from investments.models import Investment, InvestmentProduct
from investments.positions import get_portfolio_valuation
from investments.services import historical_value_in_base
from queries.occurrences import event_date
from queries.spending import bank_cost_sources, instrument_key
from queries.types import Basis
from queries.valuation import category_values, month_end
from transactions.models import Transaction


def _date_format(user):
    """Return the strftime pattern of the user's date preference, without creating a preference row."""
    stored = UserPreference.objects.filter(user=user).values_list('date_format', flat=True).first()
    choice = stored or UserPreference._meta.get_field('date_format').default
    return '%m/%d/%Y' if choice == 'MDY' else '%d/%m/%Y'


def composition(user, query, *, reader=None, conversion=None):
    """Return the rows and sources of one chart mark (``query`` is the signed token payload).

    ``reader`` is the ``FinanceReader`` of the request. A ``basis`` value that
    is not a ``Basis`` raises ``ValueError``.
    """
    basis = Basis(query.get('basis', Basis.STATEMENT))
    reader = _reader(user, reader=reader, conversion=conversion)
    period = query.get('period', 'ALL')
    if query.get('periods'):
        # Signed explicit months keep composition aligned with a shifted chart,
        # including future periods; do not fall back to today's trailing year.
        targets = [tuple(map(int, value.split('-'))) for value in query['periods']]
    elif period == 'ALL':
        today = reader.today
        targets = [add_months(today.year, today.month, -step) for step in range(12)]
    else:
        year, month = map(int, period.split('-'))
        targets = [(year, month)]
    last = month_end(date(*max(targets), 1))
    # A month before year 1 has no occurrence; the other months still count.
    months = [date(year, month, 1) for year, month in targets if year >= 1]
    cutoff = date.fromisoformat(query['cutoff']) if query.get('cutoff') else None
    missing = set()
    totals = defaultdict(lambda: Decimal('0'))
    sources = defaultdict(dict)
    conversion = reader.conversion
    base = reader.base_currency
    date_format = _date_format(user)

    def dated(label, when):
        return f'{label} · {when.strftime(date_format)}'

    def add(label, value, key, name, url, action):
        if not value:
            return
        totals[label] += value
        # Recurring/installment events can contribute in several months, but
        # link once to their original operation with the full scoped amount.
        source = sources[label].setdefault(key, {
            'label': name, 'url': url, 'action': str(action), 'value': Decimal('0'),
        })
        source['value'] += value

    scope, series = query['scope'], query['series']
    title = _('Categories and subcategories')
    if scope == 'ledger':
        snapshot = get_ledger_snapshot(user, last, reader=reader,
            projected=query.get('projected', False),
            forecast_from=date.fromisoformat(query['forecast_from']) if query.get('forecast_from') else None)
        title = _('Balances by bank and account')
        missing.update(snapshot['missing_currencies'])
        for row in snapshot['accounts']:
            if row['converted_balance'] is not None:
                account = row['account']
                add(row['label'], row['recorded_converted_balance'], f'account:{account.pk}',
                    account.name, reverse('banking:detail', args=[account.bank_id]) + f'#account-row-{account.pk}', _('Open account'))
                for obligation in row['invoice_obligations']:
                    invoice = obligation['invoice']
                    add(row['label'], -obligation['converted_amount'], f'invoice:{invoice.pk}',
                        dated(str(invoice), invoice.due_date),
                        reverse('banking:invoice_detail', args=[invoice.pk]), _('Open invoice'))
    elif scope == 'portfolio':
        title = _('Products and assets')
        valuation = get_portfolio_valuation(
            user, last, purpose=query.get('purpose'), base_currency=base,
            historical=True,
            opening_fallback_date=date.fromisoformat(query['opening_date']) if query.get('opening_date') else None,
            conversion=conversion,
        )
        missing.update(valuation['missing_currencies'])
        for position in valuation['positions']:
            product, asset, value = position['product'], position['asset'], position['base_value']
            if value is None:
                continue
            # A position is wealth remaining at the plotted cutoff, not the
            # sum of purchase/resale proceeds. Its context includes all owned
            # operations through the plotted cutoff for this pair rather than
            # an arbitrary editor or later activity outside the shown value.
            url = reverse('investments:operations') + '?' + urlencode({
                'section': 'cash' if product.purpose == InvestmentProduct.Purpose.MONTHLY_CASH else 'portfolio',
                'product': product.pk, 'asset': asset.pk, 'date_to': last.isoformat(),
            })
            add(f'{product.bank.name} > {product.name} > {asset.name}', value,
                f'position:{product.pk}:{asset.pk}', asset.name, url, _('Open investment operations'))
    elif scope == 'portfolio-flow' or series in ('investments', 'withdrawals'):
        title = _('Products and assets')
        operations = Investment.objects.filter(user=user).select_related('asset', 'product__bank', 'source_account', 'destination_account')
        if scope == 'cashflow':
            operations = operations.filter(product__purpose=InvestmentProduct.Purpose.INVESTMENT)
        if query.get('purpose'):
            operations = operations.filter(product__purpose=query['purpose'])
        for operation in operations:
            if (operation.date.year, operation.date.month) not in targets:
                continue
            expected = {'deposits': 'DEPOSIT', 'investments': 'DEPOSIT', 'withdrawals': 'WITHDRAWAL', 'yields': 'YIELD'}[series]
            if operation.kind != expected:
                continue
            if scope == 'portfolio-flow':
                value = historical_value_in_base(user, operation, base)
            else:
                account = operation.source_account if series == 'investments' else operation.destination_account
                if not account or not operation.cash_amount:
                    continue
                try:
                    value = conversion.convert(operation.cash_amount, account.currency, as_of=operation.date)
                except MissingExchangeRate:
                    value = None
            if value is None:
                missing.add(operation.currency)
            else:
                add(f'{operation.product.bank.name} > {operation.product.name} > {operation.asset.name}',
                    value, f'investment:{operation.pk}', dated(operation.get_kind_display(), operation.date),
                    reverse('investments:update', args=[operation.pk]), _('Open investment operation'))
    else:
        categories = reader.sources.categories

        def path(category_id):
            names, visited = [], set()
            while category_id in categories and category_id not in visited:
                visited.add(category_id)
                category = categories[category_id]
                names.append(category.name)
                category_id = category.parent_category_id
            return ' > '.join(reversed(names))

        income = series == 'income'

        def selected(item):
            if item.transaction_type != ('INCOME' if income else 'EXPENSE'):
                return False
            if query.get('instrument') and instrument_key(item, income=income) != query['instrument']:
                return False
            recurrence = 'installment' if item.is_installment_plan else 'fixed' if item.is_fixed else 'one_off'
            return not (query.get('recurrence') and recurrence != query['recurrence'])

        # One read over the chart months gives each selected source's
        # occurrences and category allocations in their basis months; a source
        # without an amount in these months adds nothing.
        occurrences = reader.report_sources.occurrences(
            tuple(dict.fromkeys(months)), basis, include=selected, allocations=True,
        ) if months else {}
        for item, months_of_item in occurrences.values():
            # The other report items are invoice credits (InvoiceCreditOccurrence).
            credit = not isinstance(item, Transaction)
            if credit:
                url = item.source_url
                action = _('Open invoice credit')
            elif item.reward_redemption_id:
                url = reverse('banking:redemption_update', args=[item.reward_redemption_id])
                action = _('Open reward redemption')
            else:
                url = reverse('transactions:update', args=[item.pk])
                action = _('Open transaction')
            for month in months:
                entry = months_of_item.get(month)
                if entry is None:
                    continue
                occurrence, allocations = entry
                if cutoff is not None and event_date(occurrence, basis) > cutoff:
                    continue
                for category, value in category_values(
                    reader, item, occurrence, allocations, month, missing, basis=basis, through=cutoff,
                ):
                    if query.get('category') and category.pk != query['category']:
                        continue
                    source_key = item.source_key if credit else f'transaction:{item.pk}'
                    add(path(category.pk), value, source_key,
                        dated(item.display_title, item.date), url, action)
        if scope == 'cashflow' and series == 'expenses':
            for month in months:
                for cost in bank_cost_sources(reader, month, basis, missing, through=cutoff):
                    if cost.model == 'loyaltyentry':
                        name = _('Points purchase: %(name)s') % {'name': str(cost.program_name)}
                        url = reverse('banking:entry_update', args=[cost.record_id])
                        action = _('Open points entry')
                    else:
                        name = _('IOF on reward redemption')
                        url = reverse('banking:redemption_update', args=[cost.record_id])
                        action = _('Open reward redemption')
                    add(str(_('Bank costs')), cost.value.amount, f'{cost.model}:{cost.record_id}',
                        dated(name, cost.date), url, action)

    def cents(value):
        return str(int(value.quantize(Decimal('.01')) * 100))

    rows = []
    for label, value in sorted(totals.items()):
        if value:
            members = list(sources[label].values())
            rounded = [int(cents(source['value'])) for source in members]
            difference = int(cents(value)) - sum(rounded)
            # FX can leave fractional cents. Distribute the rounding residual
            # by remainder so source amounts reconcile without changing totals.
            if difference:
                order = sorted(range(len(members)), key=lambda index:
                               members[index]['value'] * 100 - rounded[index],
                               reverse=difference > 0)
                for index in order[:abs(difference)]:
                    rounded[index] += 1 if difference > 0 else -1
            rows.append({'label': label, 'cents': cents(value), 'sources': [
                {'label': source['label'], 'url': source['url'], 'action': source['action'],
                 'cents': str(amount)}
                for source, amount in zip(members, rounded)
            ]})
    return {'title': title, 'rows': rows, 'missing': sorted(missing), 'currency': base}


@login_required
@require_GET
@never_cache
def chart_details(request):
    try:
        query = signing.loads(request.GET.get('token', ''), salt='chart-details', max_age=86400)
        if query['user'] != request.user.pk:
            return JsonResponse({'error': 'not_found'}, status=404)
        return JsonResponse(composition(request.user, query))
    except (signing.BadSignature, KeyError, ValueError, TypeError):
        return JsonResponse({'error': 'invalid_scope'}, status=400)
