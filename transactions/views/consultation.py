# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owned transaction consultation and CSV presentation."""

import csv
import json
from datetime import date
from functools import lru_cache

from django.contrib.auth.mixins import LoginRequiredMixin
from django.db.models import Count, Q
from django.http import HttpResponse, QueryDict
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import pgettext
from django.views import View
from django.views.generic import ListView

from categories.models import Category
from core import clock
from core.csv import export_row
from transactions.quick import QuickTransactionForm, quick_initial
from transactions import commitments, schedule
from transactions.forms import TransactionDateFilterForm
from transactions.models import CONFIRMATION_CHANNELS, Transaction, TransactionSplit, attach_schedule_rows
from transactions.views.commitments import schedule_month_url


def _requested_billed_month(raw_month):
    """Return a valid ``(year, month)`` pair or ``None`` for no filter."""
    if len(raw_month) != 7:
        return None
    try:
        parsed = date.fromisoformat(raw_month + '-01')
    except ValueError:
        return None
    return (parsed.year, parsed.month) if parsed.isoformat()[:7] == raw_month else None

@lru_cache(maxsize=32)
def _billed_month_window(year, month_number):
    return schedule.Window.months(date(year, month_number, 1))

def _billed_month_occurrence(item, year, month_number, *, allocations=False):
    """Return the occurrence of a transaction in a billed month, or None when that month has no amount.

    The billed month is the statement month for a credit card and the
    occurrence month otherwise (``transactions.schedule``).
    """
    occurrences = schedule.expand((item.schedule_source(splits=allocations),),
                                  _billed_month_window(year, month_number), allocations=allocations)
    return occurrences[0] if occurrences else None

def _filter_transactions_by_billed_month(queryset, raw_month):
    requested_month = _requested_billed_month(raw_month)
    if requested_month is None:
        return queryset
    year, month_number = requested_month
    # The R4 rows decide the amount of each month: a skipped month has none.
    if hasattr(queryset, 'with_schedule_flags') and 'schedule_row_flags' not in queryset.query.annotations:
        queryset = queryset.with_schedule_flags()
    items = attach_schedule_rows(queryset)
    return [txn for txn in items if _billed_month_occurrence(txn, year, month_number)]

class TransactionListView(LoginRequiredMixin, ListView):
    """Progressive GET filters over owned economic events.

    Type-card counts precede category/recurrence refinement. A billed-month
    request expands each source once with the occurrence engine; otherwise
    aggregation and filtering remain in SQL. Ordering always has a unique
    tie-breaker, and amount sorting uses the stored full native amount, as
    displayed in the existing rows.
    """

    model = Transaction
    template_name = 'transactions/list.html'
    context_object_name = 'transactions'
    paginate_by = 10

    SORT_OPTIONS = {
        'newest': ('-date', '-created_at', '-pk'),
        'oldest': ('date', 'created_at', 'pk'),
        'updated': ('-updated_at', '-pk'),
        'highest': ('-amount', '-date', '-created_at', '-pk'),
        'lowest': ('amount', '-date', '-created_at', '-pk'),
    }

    def _selected_sort(self):
        sort = self.request.GET.get('sort')
        return sort if sort in self.SORT_OPTIONS else 'newest'

    def get(self, request, *args, **kwargs):
        self.date_filter_form = TransactionDateFilterForm(request.GET, user=request.user)
        if self.date_filter_form.is_valid():
            chosen = self.date_filter_form.cleaned_data['date']
            if chosen and request.GET.get('date') != chosen.isoformat():
                params = request.GET.copy()
                params['date'] = chosen.isoformat()
                return redirect(request.path + '?' + params.urlencode())
        return super().get(request, *args, **kwargs)

    def get_queryset(self):
        queryset = Transaction.objects.filter(user=self.request.user).select_related(
            'category', 'bank_account__bank', 'debit_card__account__bank',
            'credit_card__account__bank', 'reward_redemption__target_account'
        ).prefetch_related('splits__category').with_schedule_flags()

        # FR17: free-text search across everything the row displays, so
        # "salary" finds the transaction whether the word is in its title,
        # its notes, or the name of its category/banking instrument. Filtering
        # still starts from the user's own rows, so search can never reach
        # another user's data (PRD R3).
        search = self.request.GET.get('q', '').strip()
        if search:
            matching = (
                Q(title__icontains=search)
                | Q(notes__icontains=search)
                | Q(category__name__icontains=search)
                | Q(splits__category__name__icontains=search)
                | Q(bank_account__name__icontains=search)
                | Q(bank_account__bank__name__icontains=search)
                | Q(debit_card__name__icontains=search)
                | Q(debit_card__account__name__icontains=search)
                | Q(debit_card__account__bank__name__icontains=search)
                | Q(credit_card__name__icontains=search)
                | Q(credit_card__account__name__icontains=search)
                | Q(credit_card__account__bank__name__icontains=search)
            )
            # Generated titles are translated at display time, including the
            # expenses backfilled from installations in either language.
            if search.casefold() in _('IOF on reward redemption').casefold():
                matching |= Q(reward_redemption__isnull=False)
            queryset = queryset.filter(matching).distinct()

        self.filters = QueryDict(mutable=True)
        if search:
            self.filters['q'] = search
        selected_date = self.date_filter_form.cleaned_data.get('date')
        if selected_date:
            self.filters['date'] = selected_date.isoformat()
            queryset = queryset.filter(date=selected_date)

        # Normalize the list's month independently of the unchanged CSV API.
        raw_month = self.request.GET.get('month', '').strip()
        try:
            selected_month = date.fromisoformat(raw_month + '-01')
        except ValueError:
            selected_month = None
        if selected_month and selected_month.isoformat()[:7] == raw_month:
            self.filters['month'] = raw_month
        self.filters['sort'] = self._selected_sort()
        queryset = queryset.order_by(*self.SORT_OPTIONS[self.filters['sort']])
        rows = _filter_transactions_by_billed_month(queryset, self.filters.get('month', ''))
        monthly = isinstance(rows, list)
        if monthly:
            counts = {kind: 0 for kind in Transaction.TransactionType.values}
            for item in rows:
                counts[item.transaction_type] += 1
        else:
            counts = dict(rows.order_by().values('transaction_type').annotate(
                count=Count('pk', distinct=True),
            ).values_list('transaction_type', 'count'))
        self.type_counts = counts
        self.has_transactions = bool(sum(counts.values())) or Transaction.objects.filter(
            user=self.request.user,
        ).exists()

        kind = self.request.GET.get('type', '')
        if kind in Transaction.TransactionType.values:
            self.filters['type'] = kind
            rows = ([item for item in rows if item.transaction_type == kind]
                    if monthly else rows.filter(transaction_type=kind))
        recurrence = self.request.GET.get('recurrence', '')
        predicates = {
            'fixed': Q(is_fixed=True),
            'installment': Q(is_fixed=False, installments__gt=1),
            'oneoff': Q(is_fixed=False, installments=1),
        }
        if recurrence in predicates and not (kind == 'INCOME' and recurrence == 'installment'):
            self.filters['recurrence'] = recurrence
            if monthly:
                rows = [item for item in rows if (
                    'fixed' if item.is_fixed else
                    'installment' if item.is_installment_plan else 'oneoff'
                ) == recurrence]
            else:
                rows = rows.filter(predicates[recurrence])

        if monthly:
            category_ids = {category.pk for item in rows for category, _amount in item.category_allocations_for(item.amount)}
        else:
            category_ids = set(rows.filter(splits__isnull=True).order_by().values_list('category_id', flat=True))
            category_ids.update(TransactionSplit.objects.filter(transaction__in=rows).values_list('category_id', flat=True))
        self.category_choices = list(Category.objects.filter(
            user=self.request.user, pk__in=category_ids,
        ).select_related('parent_category'))
        category = self.request.GET.get('category', '')
        if category in {str(item.pk) for item in self.category_choices}:
            self.filters['category'] = category
            rows = ([item for item in rows if any(str(cat.pk) == category for cat, _amount in item.category_allocations_for(item.amount))]
                    if monthly else rows.filter(Q(splits__isnull=True, category_id=category) | Q(splits__category_id=category)).distinct())
        return rows

    def _filter_url(self, **changes):
        params = self.filters.copy()
        for key, value in changes.items():
            if value:
                params[key] = value
            else:
                params.pop(key, None)
        return reverse('transactions:list') + '?' + params.urlencode()

    def _current_amounts(self, items):
        """Give each recurring source on the page the amount in effect this month (R4).

        ``current_amount`` and ``current_amount_from`` are set only when an
        amount change gives another amount than the stored one. The list
        query has the ``with_schedule_flags`` annotation, so this loads rows
        only for sources that have them: at most two queries, none without
        R4 rows.
        """
        sources = [item for item in items if item.is_commitment_source and not item.reward_redemption_id]
        missing = [item for item in sources if '_schedule_rows' not in item.__dict__]
        if missing:
            attach_schedule_rows(missing, user_id=self.request.user.pk)
        index = schedule.month_index(clock.today())
        for item in sources:
            steps = schedule.amount_steps(item.schedule_source())
            month, amount = steps[0]
            for step_month, step_amount in steps[1:]:
                if schedule.month_index(step_month) <= index:
                    month, amount = step_month, step_amount
            if amount != item.amount:
                item.current_amount, item.current_amount_from = amount, month

    def _awaiting_confirmation(self):
        """Return the months that wait for confirmation, one entry for each source (R4); never write.

        A month waits when its status is expected and its cash date is before
        today (``MonthRow.awaiting``). The page reads ``schedule_months``, the
        read model of the schedule page in this layer: ``queries`` is a higher
        layer (docs/v2/architecture.md#target-layers). The sources load with
        one query; their rows load only when they exist.
        """
        today = clock.today()
        sources = Transaction.objects.filter(
            user=self.request.user, is_fixed=True, installments=1, requires_confirmation=True,
            confirmation_start__isnull=False, confirmation_start__lte=today,
            reward_redemption__isnull=True, payment_channel__in=CONFIRMATION_CHANNELS,
        ).select_related('bank_account', 'debit_card__account').with_schedule_flags().order_by('pk')
        entries, count = [], 0
        for item in attach_schedule_rows(sources, user_id=self.request.user.pk):
            waiting = [row for row in commitments.schedule_months(item, item.confirmation_start, today, today=today)
                       if row.awaiting]
            if waiting:
                count += len(waiting)
                entries.append({'transaction_id': item.pk, 'title': item.title,
                                'month': waiting[0].month, 'count': len(waiting),
                                'schedule_url': schedule_month_url(item.pk, waiting[0].month)})
        return {'count': count, 'sources': entries}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        self._current_amounts(context['transactions'])
        context['row_origin'] = self.request.get_full_path()
        context['quick_form'] = QuickTransactionForm(user=self.request.user, initial=quick_initial(self.request.user))
        kind = self.filters.get('type', '')
        recurrence = self.filters.get('recurrence', '')
        extra_filter_count = sum((
            bool(self.filters.get('category')),
            bool(recurrence),
            bool(self.filters.get('date')),
            self.filters['sort'] != 'newest',
        ))
        context.update({
            'filter_params': self.filters,
            'search_query': self.filters.get('q', ''),
            'selected_month': self.filters.get('month', ''),
            'selected_date': self.filters.get('date', ''),
            'date_filter_form': self.date_filter_form,
            'selected_type': kind,
            'selected_sort': self.filters['sort'],
            'selected_category': self.filters.get('category', ''),
            'selected_recurrence': recurrence,
            'extra_filter_count': extra_filter_count,
            'awaiting_confirmation': self._awaiting_confirmation(),
            'category_choices': self.category_choices,
            'has_transactions': self.has_transactions,
            'has_filters': any(key != 'sort' for key in self.filters) or self.filters['sort'] != 'newest',
            'type_cards': [{
                'label': label,
                'value': value,
                'selected': kind == value,
                'count': self.type_counts.get(value, 0) if value else sum(self.type_counts.values()),
                'url': self._filter_url(type=value, category=None, recurrence=(
                    None if value == 'INCOME' and recurrence == 'installment' else recurrence
                )),
            } for value, label in [('', _('All')), ('INCOME', pgettext('transaction type filter', 'Income')), ('EXPENSE', _('Expenses'))]],
            'recurrence_links': [{
                'label': label,
                'selected': recurrence == value,
                'url': self._filter_url(recurrence=value, category=None),
            } for value, label in [('', _('All')), ('fixed', pgettext('transaction recurrence filter', 'Fixed')),
                                  ('installment', pgettext('transaction recurrence filter', 'Installments')),
                                  ('oneoff', pgettext('transaction recurrence filter', 'One-off'))]
               if not (kind == 'INCOME' and value == 'installment')],
        })
        return context

class TransactionExportView(LoginRequiredMixin, View):
    """Download the user's transactions, optionally for one billed month."""

    def get(self, request):
        spreadsheet = request.GET.get('format') == 'spreadsheet'
        raw_month = request.GET.get('month', '')
        selected_month = _requested_billed_month(raw_month)
        transactions = Transaction.objects.filter(user=request.user).select_related(
            'category', 'bank_account__bank', 'debit_card__account__bank',
            'credit_card__account__bank',
        ).prefetch_related('splits__category').order_by('-date', '-created_at', '-pk')
        # The monthly amount follows the engine with the R4 rows; total_amount
        # stays the stored amount.
        transactions = attach_schedule_rows(transactions.with_schedule_flags(), user_id=request.user.pk)
        if selected_month:
            # One expansion gives the amount and the category allocations of
            # each transaction in the billed month.
            exported = [(item, occurrence) for item in transactions if (
                occurrence := _billed_month_occurrence(item, *selected_month, allocations=True))]
        else:
            exported = [(item, None) for item in transactions]

        filename = 'transactions.csv'
        if selected_month:
            filename = f'transactions-{selected_month[0]}-{selected_month[1]:02d}.csv'
        if spreadsheet:
            filename = filename.removesuffix('.csv') + '-spreadsheet.csv'

        response = HttpResponse(content_type='text/csv; charset=utf-8')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        response.write('\ufeff')
        writer = csv.writer(response)
        writer.writerow((
            'transaction_date', 'billed_month', 'title', 'transaction_type',
            'category', 'payment_channel', 'bank', 'account', 'credit_card',
            'currency', 'amount', 'total_amount', 'installments', 'is_fixed',
            'fixed_until', 'notes', 'category_splits', 'installment_start',
        ))

        for item, occurrence in exported:
            account = item.payment_account
            if occurrence is not None:
                billed_month, amount = occurrence.reference_month, occurrence.amount
            else:
                billed_month, amount = item.billed_month, item.amount
            rows = item.splits.all()
            category_splits = ''
            if rows:
                if occurrence is not None:
                    categories = {row.category_id: row.category for row in rows}
                    allocations = [(categories[category_id], value) for category_id, value in occurrence.allocations]
                else:
                    allocations = item.category_allocations_for(amount)
                category_splits = json.dumps([
                    {'category_id': category.pk, 'category': category.name, 'amount': str(value)}
                    for category, value in allocations], ensure_ascii=False)
            writer.writerow(export_row((
                item.date.isoformat(),
                billed_month.isoformat() if billed_month else '',
                item.display_title,
                item.transaction_type,
                item.category.name,
                item.payment_channel,
                account.bank.name if account else '',
                account.name if account else '',
                item.credit_card.name if item.credit_card_id else '',
                item.native_currency,
                amount,
                item.amount,
                item.installments,
                str(item.is_fixed).lower(),
                item.fixed_until.isoformat() if item.fixed_until else '',
                item.notes,
                category_splits,
                item.installment_start,
            ), spreadsheet=spreadsheet))
        return response
