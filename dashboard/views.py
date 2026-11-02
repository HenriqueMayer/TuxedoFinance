from datetime import date
from calendar import monthrange

from dashboard.selection import selection_data, attach_details
from banking.services import ConversionContext
from dashboard.ledger_read import LedgerReadContext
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
    _transactions,
    get_account_evolution,
    get_dashboard_summary,
    get_expenses_by_recurrence,
    get_instrument_activity,
)
from transactions.services import ensure_ledger_current


# The legacy ALL query value selects a rolling year, not the full ledger.
HISTORY_MONTHS = 12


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


def _is_projectable(year, month):
    earliest_year, _ = add_months(year, month, -1)
    latest_year, _ = add_months(year, month, OUTLOOK_MONTHS - 1)
    today = clock.today()
    max_year, max_month = add_months(today.year, today.month, 12 - OUTLOOK_MONTHS)
    return (date.min.year <= earliest_year and latest_year <= date.max.year
            and (year, month) <= (max_year, max_month))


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


def _is_offset_window_safe(year, month):
    earliest_year, _ = add_months(year, month, -EVOLUTION_PAST_MONTHS - 1)
    latest_year, latest_month = add_months(
        year, month, EVOLUTION_MONTHS - EVOLUTION_PAST_MONTHS - 1
    )
    today = clock.today()
    # The ledger horizon ends on today's day next year, so its last calendar
    # month is only partial. Display at most the preceding complete month.
    max_year, max_month = add_months(today.year, today.month, 11)
    return (
        date.min.year <= earliest_year
        and latest_year <= date.max.year
        and (latest_year, latest_month) <= (max_year, max_month)
    )


def monthly_context(request, conversion, *, transactions=None, category_selection=False, ledger=None):
    """Retain the dashboard's dated month semantics in the analytical workspace."""
    year, month = _selected_month(request, _is_projectable)
    context = get_dashboard_summary(request.user, year, month, conversion=conversion,
                                    transactions=transactions, ledger=ledger)
    today = clock.today()
    if category_selection:
        context['category_selection'] = selection_data(
            context['expense_categories'], [('total', _('Expenses'))], label='name')
        cutoff = min(today, date(year, month, monthrange(year, month)[1])) if (year, month) <= (today.year, today.month) else None
        attach_details(context['category_selection'], request.user, 'categories',
                       context['expense_categories'], ['expenses'], period=f'{year:04d}-{month:02d}',
                       cutoff=cutoff.isoformat() if cutoff else None)
    context['selected_month_param'] = f'{year:04d}-{month:02d}'
    for direction, step in (('previous', -1), ('next', 1)):
        adjacent_year, adjacent_month = add_months(year, month, step)
        context[f'{direction}_month_param'] = f'{adjacent_year:04d}-{adjacent_month:02d}'
        context[f'has_{direction}_month'] = _is_projectable(adjacent_year, adjacent_month)
    return context


class DashboardIndexView(LoginRequiredMixin, TemplateView):
    template_name = 'dashboard/index.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        # TemplateView calls this only for GET and HEAD.
        ensure_ledger_current(self.request.user)
        conversion = ConversionContext(self.request.user)
        context.update(monthly_context(self.request, conversion))
        context['setup_steps'] = setup_steps(self.request.user, self.request.get_full_path())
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
        # TemplateView calls this only for GET and HEAD, including the HTMX parts.
        ensure_ledger_current(user)
        conversion = ConversionContext(user)
        ledger = LedgerReadContext(user)
        transactions = _transactions(user)
        partial = (self.request.headers.get('HX-Request') == 'true'
                   and self.request.headers.get('HX-Boosted') != 'true')
        monthly_only = partial and self.request.headers.get('HX-Target') == 'finance-monthly-analysis'
        if not monthly_only:
            context.update(self._reports_context(conversion, transactions, ledger))
        if not partial or monthly_only:
            monthly = monthly_context(self.request, conversion, transactions=transactions,
                                      category_selection=True, ledger=ledger)
            # Missing evidence belongs to the island displaying those amounts;
            # a different cursor must not replace another island's warning.
            monthly['monthly_missing_currencies'] = monthly.pop('missing_currencies')
            context.update(monthly)
        return context

    def _reports_context(self, conversion, transactions, ledger):
        context = {}
        offset = _parse_charts_offset(self.request, _is_offset_window_safe)
        # All report islands read the same owned sources. Sharing this list
        # avoids hydrating the full history and split relations three times.
        evolution = get_account_evolution(self.request.user, offset=offset, conversion=conversion,
                                          transactions=transactions, ledger=ledger)
        months = evolution['months']
        context.update(
            {
                'evolution': evolution,
                'charts_offset': offset,
                'previous_offset_param': offset - 1,
                'next_offset_param': offset + 1,
                'has_previous_window': _is_offset_window_safe(
                    *add_months(evolution['anchor_year'], evolution['anchor_month'], -1)
                ),
                'has_next_window': _is_offset_window_safe(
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
        today = clock.today()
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
        activity = get_instrument_activity(self.request.user, window=instrument_window, conversion=conversion, transactions=transactions)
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
            recurrence = get_expenses_by_recurrence(
                self.request.user, months=HISTORY_MONTHS, conversion=conversion, transactions=transactions,
            )
            context['installment_window_label'] = _('Last 12 months')
        else:
            recurrence = get_expenses_by_recurrence(self.request.user, year, month, conversion=conversion, transactions=transactions)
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
        attach_details(context['balance_selection'], self.request.user, 'ledger', months, ['balance'],
            projected=True, forecast_from=today.isoformat())
        attach_details(context['cashflow_selection'], self.request.user, 'cashflow', months, ['income', 'withdrawals', 'expenses', 'investments'])
        attach_details(context['instrument_selection'], self.request.user, 'instruments',
            activity['instruments'], ['expenses', 'income'],
            periods=[f'{year:04d}-{month:02d}' for year, month in instrument_window])
        attach_details(context['recurrence_selection'], self.request.user, 'recurrence', [row for row in recurrence['slices'] if row['draw']], ['expenses'], period=installment_value)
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
