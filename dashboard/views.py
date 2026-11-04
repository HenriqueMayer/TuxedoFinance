import functools
from datetime import date

from dashboard.selection import selection_data, attach_details
from core import clock
from core.features import feature_available
from core.onboarding import setup_steps

from django.contrib.auth.mixins import LoginRequiredMixin
from django.utils.formats import date_format
from django.utils.translation import gettext_lazy as _
from django.views.generic import TemplateView

from dashboard.charts import (
    build_bar_chart,
    build_donut_chart,
    build_instrument_chart,
    build_line_chart,
)
from dashboard.services import (
    EVOLUTION_MONTHS,
    EVOLUTION_PAST_MONTHS,
    OUTLOOK_MONTHS,
    add_months,
    get_account_evolution,
    get_expenses_by_recurrence,
    get_instrument_activity,
    live_panels,
    month_analysis,
    month_performance,
)
from planning import attention
from queries.reader import FinanceReader
from queries.types import Basis
from transactions.projection import last_forecast_month
from transactions.services import read_ledger_state


# The legacy ALL query value selects a rolling year, not the full ledger.
HISTORY_MONTHS = 12
# The Analytics cursors that a basis change keeps (templates/analytics/_basis_control.html).
CURSOR_PARAMETERS = ('month', 'charts_offset', 'instrument_month', 'installment_month')


def _selected_month(request, in_range):
    today = clock.today()
    year_part, _, month_part = request.GET.get('month', '').partition('-')
    if year_part.isdigit() and month_part.isdigit():
        year, month = int(year_part), int(month_part)
        if 1 <= month <= 12 and in_range(year, month):
            return year, month
    return today.year, today.month


def _is_representable(year, month):
    return date.min.year <= year <= date.max.year


def _forward_limit(covered_through, current_window_months):
    """Return ``(year, month)``: the last month that a forward control may show.

    It is ``last_forecast_month(covered_through, today)``. The stored coverage
    limits only forward navigation, so the result is never before the last
    month of the window of the current month, ``current_window_months``
    months after it. ``covered_through`` is ``LedgerReadState.covered_through``;
    None means no coverage limit.
    """
    today = clock.today()
    last = last_forecast_month(covered_through, today)
    return max((last.year, last.month), add_months(today.year, today.month, current_window_months))


def _is_projectable(year, month, covered_through=None):
    """Return whether Home and Analytics may select ``month``.

    The outlook of a selected month has ``OUTLOOK_MONTHS`` months. Its last
    month must be on or before ``_forward_limit``.
    """
    earliest_year, _ = add_months(year, month, -1)
    latest_year, latest_month = add_months(year, month, OUTLOOK_MONTHS - 1)
    return (date.min.year <= earliest_year and latest_year <= date.max.year
            and (latest_year, latest_month) <= _forward_limit(covered_through, OUTLOOK_MONTHS - 1))


def _parse_month_or_all(request, param_name, in_range):
    raw = request.GET.get(param_name, '').strip().upper()
    if not raw or raw == 'ALL':
        return 'ALL', None, None
    year_part, _, month_part = raw.partition('-')
    if not (year_part.isdigit() and month_part.isdigit()):
        return 'ALL', None, None
    year, month = int(year_part), int(month_part)
    if not (1 <= month <= 12 and in_range(year, month)):
        return 'ALL', None, None
    return f'{year:04d}-{month:02d}', year, month


def _parse_charts_offset(request, in_range):
    try:
        offset = int(request.GET.get('charts_offset', '').strip())
    except ValueError:
        return 0
    today = clock.today()
    if not in_range(*add_months(today.year, today.month, offset)):
        return 0
    return offset


def _is_offset_window_safe(year, month, covered_through=None):
    """Return whether the Analytics report window anchored on ``month`` may show.

    The last month of the window must be on or before ``_forward_limit``.
    """
    months_after_anchor = EVOLUTION_MONTHS - EVOLUTION_PAST_MONTHS - 1
    earliest_year, _ = add_months(year, month, -EVOLUTION_PAST_MONTHS - 1)
    latest_year, latest_month = add_months(year, month, months_after_anchor)
    # Page loads do not synchronize, so the stored rows can end before the
    # forecast window of today plus 11 months. The limit stops the window at
    # the last month that the stored rows cover completely.
    return (
        date.min.year <= earliest_year
        and latest_year <= date.max.year
        and (latest_year, latest_month) <= _forward_limit(covered_through, months_after_anchor)
    )


def _selected_basis(request):
    """Return the spending basis of an Analytics request: ``statement`` (any case) or else payment.

    An empty or unknown value means the payment basis, as no value does.
    """
    return Basis.STATEMENT if request.GET.get('basis', '').strip().lower() == Basis.STATEMENT else Basis.PAYMENT


def _cursor_fields(request):
    """Return ``{name, value}`` for each Analytics cursor: its raw query value, or None when it is absent."""
    return [{'name': name, 'value': request.GET.get(name)} for name in CURSOR_PARAMETERS]


def monthly_context(request, reader, *, basis, analysis=False, covered_through=None):
    """Return the keys of the selected month: Home performance, or the Analytics island with ``analysis``.

    Both keep the dated month semantics of the dashboard (``_selected_month``).
    ``covered_through`` limits the forward months (``_is_projectable``).
    """
    in_range = functools.partial(_is_projectable, covered_through=covered_through)
    year, month = _selected_month(request, in_range)
    if analysis:
        context = month_analysis(reader, year, month, basis=basis)
        context['category_selection'] = selection_data(
            context['expense_categories'], [('total', _('Expenses'))], label='name')
        cutoff = context['period_cutoff']
        attach_details(context['category_selection'], request.user, 'categories',
                       context['expense_categories'], ['expenses'], period=f'{year:04d}-{month:02d}',
                       cutoff=cutoff.isoformat() if cutoff else None, basis=basis.value)
    else:
        context = month_performance(reader, year, month, basis=basis)
    context['selected_month_param'] = f'{year:04d}-{month:02d}'
    for direction, step in (('previous', -1), ('next', 1)):
        adjacent_year, adjacent_month = add_months(year, month, step)
        context[f'{direction}_month_param'] = f'{adjacent_year:04d}-{adjacent_month:02d}'
        context[f'has_{direction}_month'] = in_range(adjacent_year, adjacent_month)
    return context


def _setup_steps(request, reader):
    """Return the setup steps of Home (``core.onboarding.setup_steps``).

    The reader holds every account of the owner, with its bank, and every
    category. When both exist, no step applies, and Home reads nothing more.
    """
    sources = reader.sources
    if sources.accounts and sources.categories:
        return []
    return setup_steps(request.user, request.get_full_path())


class DashboardIndexView(LoginRequiredMixin, TemplateView):
    template_name = 'dashboard/index.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # TemplateView calls this only for GET and HEAD. A page load only
        # reads the ledger state and never synchronizes (R3 step B).
        ledger = read_ledger_state(self.request.user)
        # One reader for the request, created after the ledger check.
        reader = FinanceReader(self.request.user)
        # R9: Home counts spending on the payment basis; a basis query is ignored.
        context.update(monthly_context(self.request, reader, basis=Basis.PAYMENT,
                                       covered_through=ledger.covered_through))
        # A synchronization stores the card statements through the month of
        # its horizon, one month after the forecast window of its day. The
        # open-invoice list ends at the window of today, so it does not change
        # after the first synchronization of a month.
        context.update(live_panels(reader, statements_through=last_forecast_month(None, reader.today)))
        # The plan summary of the current month (decision D4-18) uses the
        # same reader, so it reuses the records that the panels loaded.
        context['plan_summary'] = attention.home_summary(self.request.user, reader)
        context['spending_basis'] = Basis.PAYMENT.value
        context['setup_steps'] = _setup_steps(self.request, reader)
        from ingestion.models import ImportBatch
        # Staged statements are decisions awaiting review, never posted cash.
        pending = ImportBatch.objects.filter(user=self.request.user, status__in=[ImportBatch.Status.STAGED, ImportBatch.Status.READY]).select_related('account') if feature_available('imports') else ImportBatch.objects.none()
        context['pending_import_count'] = pending.count()
        context['pending_imports'] = list(pending[:3])
        return context


class DashboardReportsView(LoginRequiredMixin, TemplateView):
    template_name = 'dashboard/reports.html'

    def get_template_names(self):
        if self.request.headers.get('HX-Request') == 'true' and self.request.headers.get('HX-Boosted') != 'true':
            if self.request.headers.get('HX-Target') == 'finance-monthly-analysis':
                return ['analytics/_monthly.html']
            return ['dashboard/_reports_charts.html']
        return [self.template_name]

    def get_installment_month(self):
        raw = self.request.GET.get('installment_month', '').strip().upper()
        if not raw:
            today = clock.today()
            return f'{today:%Y-%m}', today.year, today.month
        return _parse_month_or_all(
            self.request, 'installment_month', _is_representable
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        # TemplateView calls this only for GET and HEAD, including the HTMX
        # parts. A page load only reads the ledger state and never
        # synchronizes (R3 step B).
        ledger = read_ledger_state(user)
        # One reader serves both islands of the request.
        reader = FinanceReader(user)
        basis = _selected_basis(self.request)
        partial = (self.request.headers.get('HX-Request') == 'true'
                   and self.request.headers.get('HX-Boosted') != 'true')
        monthly_only = partial and self.request.headers.get('HX-Target') == 'finance-monthly-analysis'
        context.update(
            spending_basis=basis.value,
            current_month_date=reader.today.replace(day=1),
            basis_cursor_fields=_cursor_fields(self.request),
        )
        if not monthly_only:
            context.update(self._reports_context(reader, basis, ledger.covered_through))
        if not partial or monthly_only:
            monthly = monthly_context(self.request, reader, basis=basis, analysis=True,
                                      covered_through=ledger.covered_through)
            # Missing evidence belongs to the island displaying those amounts;
            # a different cursor must not replace another island's warning.
            monthly['monthly_missing_currencies'] = monthly.pop('missing_currencies')
            context.update(monthly)
        return context

    def _reports_context(self, reader, basis, covered_through):
        context = {}
        user = self.request.user
        window_safe = functools.partial(_is_offset_window_safe, covered_through=covered_through)
        offset = _parse_charts_offset(self.request, window_safe)
        # The report islands read through the reader of the request, which
        # loads the owner's sources once. The page renders no twelve-month
        # category rows.
        evolution = get_account_evolution(user, offset=offset, basis=basis, reader=reader, categories=False)
        months = evolution['months']
        context.update(
            {
                'evolution': evolution,
                'charts_offset': offset,
                'previous_offset_param': offset - 1,
                'next_offset_param': offset + 1,
                'has_previous_window': window_safe(
                    *add_months(evolution['anchor_year'], evolution['anchor_month'], -1)
                ),
                'has_next_window': window_safe(
                    *add_months(evolution['anchor_year'], evolution['anchor_month'], 1)
                ),
                'balance_chart': build_line_chart(
                    months, [float(row['closing_balance']) for row in months]
                ),
                'cashflow_chart': build_bar_chart(
                    months,
                    [
                        {
                            'name': _('Income'),
                            'tone': 'income',
                            'stack': 'inflow',
                            'values': [float(row['income']) for row in months],
                        },
                        {
                            'name': _('Withdrawals'),
                            'tone': 'withdrawal',
                            'stack': 'inflow',
                            'values': [float(row['withdrawals']) for row in months],
                        },
                        {
                            'name': _('Expenses'),
                            'tone': 'expense',
                            'stack': 'outflow',
                            'values': [float(row['expenses']) for row in months],
                        },
                        {
                            'name': _('Investments'),
                            'tone': 'investment',
                            'stack': 'outflow',
                            'values': [float(row['investments']) for row in months],
                        },
                    ],
                ),
            }
        )

        # This chart has its own monthly cursor. Never derive it from the
        # balance/cash-flow window; absent or obsolete filters mean this month.
        today = reader.today
        raw_period = self.request.GET.get('instrument_month', '').strip().upper()
        period_value, period_year, period_month = _parse_month_or_all(
            self.request, 'instrument_month', _is_representable,
        )
        if period_year is None:
            period_year, period_month = today.year, today.month
        current_param = f'{today.year:04d}-{today.month:02d}'
        if raw_period == 'ALL':
            instrument_window = [add_months(today.year, today.month, -step)
                                 for step in range(HISTORY_MONTHS)]
            window_label = _('Last 12 months')
        else:
            period_value = f'{period_year:04d}-{period_month:02d}'
            instrument_window = [(period_year, period_month)]
            window_label = date_format(date(period_year, period_month, 1), 'F Y')
        context['instrument_month_param'] = period_value
        context['instrument_window_label'] = window_label
        context['instrument_current_month'] = current_param
        for direction, step in [('previous', -1), ('next', 1)]:
            year, month = add_months(period_year, period_month, step)
            context[f'instrument_{direction}_month'] = (
                f'{year:04d}-{month:02d}' if _is_representable(year, month) else None
            )
        activity = get_instrument_activity(user, window=instrument_window, basis=basis, reader=reader)
        context['instrument_activity'] = activity
        context['instrument_chart'] = self._instrument_chart(activity)

        installment_value, year, month = self.get_installment_month()
        context['installment_month_param'] = installment_value
        context['installment_current_month'] = current_param
        navigation_year, navigation_month = (
            (year, month) if year is not None else (today.year, today.month)
        )
        for direction, step in [('previous', -1), ('next', 1)]:
            adjacent_year, adjacent_month = add_months(
                navigation_year, navigation_month, step
            )
            context[f'installment_{direction}_month'] = (
                f'{adjacent_year:04d}-{adjacent_month:02d}'
                if _is_representable(adjacent_year, adjacent_month)
                else None
            )
        if installment_value == 'ALL':
            recurrence = get_expenses_by_recurrence(user, months=HISTORY_MONTHS, basis=basis, reader=reader)
            context['installment_window_label'] = _('Last 12 months')
        else:
            recurrence = get_expenses_by_recurrence(user, year, month, basis=basis, reader=reader)
            context['installment_window_label'] = date_format(date(year, month, 1), 'F Y')
        context['recurrence_breakdown'] = recurrence
        context['recurrence_chart'] = (
            build_donut_chart([row for row in recurrence['slices'] if row['draw']])
            if any(row['draw'] for row in recurrence['slices'])
            else None
        )
        context['cashflow_selection'] = selection_data(months, [
            ('income', _('Income')), ('withdrawals', _('Withdrawals')),
            ('expenses', _('Expenses')), ('investments', _('Investments')),
        ], chart=context['cashflow_chart'])
        context['recurrence_selection'] = selection_data(
            [row for row in recurrence['slices'] if row['draw']], [('value', _('Expenses'))], label='name')
        context['instrument_selection'] = selection_data(activity['instruments'], [
            ('expense_total', _('Expenses')), ('income_total', _('Income')),
        ], label='label', chart=context['instrument_chart'])
        context['balance_selection'] = selection_data(months, [('closing_balance', _('Balance'))], mode='change', opening=evolution['opening_balance'], chart=context['balance_chart'])
        # Balances do not depend on the basis; the spending scopes carry it.
        attach_details(context['balance_selection'], user, 'ledger', months, ['balance'],
            projected=True, forecast_from=today.isoformat())
        attach_details(context['cashflow_selection'], user, 'cashflow', months,
            ['income', 'withdrawals', 'expenses', 'investments'], basis=basis.value)
        attach_details(context['instrument_selection'], user, 'instruments',
            activity['instruments'], ['expenses', 'income'],
            periods=[f'{year:04d}-{month:02d}' for year, month in instrument_window], basis=basis.value)
        attach_details(context['recurrence_selection'], user, 'recurrence',
            [row for row in recurrence['slices'] if row['draw']], ['expenses'], period=installment_value,
            basis=basis.value)
        context['recurrence_selection']['mode'] = 'donut'
        context['instrument_selection']['mode'] = 'items'
        context['missing_currencies'] = sorted(
            set(evolution['missing_currencies'])
            | set(activity['missing_currencies'])
            | set(recurrence['missing_currencies'])
        )
        context['report_missing_currencies'] = context['missing_currencies']
        return context

    @staticmethod
    def _instrument_chart(activity):
        rows = activity['instruments']
        if not rows:
            return None
        return build_instrument_chart(
            rows,
            [
                {
                    'name': _('Expenses'),
                    'tone': 'expense',
                    'values': [float(row['expense_total']) for row in rows],
                },
                {
                    'name': _('Income'),
                    'tone': 'income',
                    'values': [float(row['income_total']) for row in rows],
                },
            ],
        )
