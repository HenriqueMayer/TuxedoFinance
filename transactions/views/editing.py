# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owned transaction editing and atomic category-allocation submissions."""

from datetime import date
from urllib.parse import urlsplit

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.messages.views import SuccessMessageMixin
from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.forms import inlineformset_factory
from django.forms.models import model_to_dict
from django.http import QueryDict
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils.formats import date_format
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_safe
from django.views.generic import CreateView, DeleteView, UpdateView
from django.views.generic.edit import ModelFormMixin

from banking.models import BankAccount, CreditCard, DebitCard
from core.navigation import ReturnContextMixin, return_url, with_return_url
from core.onboarding import setup_steps
from transactions import commitments, schedule
from transactions.forms import (
    BaseTransactionSplitFormSet, TransactionForm, TransactionSplitForm,
)
from transactions.models import Transaction, TransactionSplit
from transactions.quick import QuickTransactionForm, full_form_values, quick_initial
from transactions.services import sync_user_ledger
from transactions.views.consultation import TransactionListView
from transactions.projection import ProjectionLimitExceeded, validate_occurrences


def financial_effect(item, *, pending_change=None):
    """Explain validated source semantics without synchronizing or posting rows.

    ``pending_change`` is the unsaved ``(month, amount)`` of the edit form's
    From month scope (A9). It joins the amount changes as Save would store it:
    it replaces a stored change of the same month.
    """
    source = item.schedule_source()
    if source.instrument.is_credit_card:
        # Opening installment imports skip earlier invoices. Reuse the same
        # first tracked month as projection, rather than showing a skipped bill.
        billed_month, _count = schedule.occurrence_window(source, date.max)
        payment_date = schedule.statement_due_date(source.instrument, billed_month) if billed_month else None
    else:
        billed_month, payment_date = schedule.offset_month(source.date, 0), source.date
    commitment = item.is_commitment_source and not item.reward_redemption_id
    amount_changes = ()
    if commitment:
        steps = schedule.amount_steps(source)
        amount_changes = steps[1:]
        if pending_change is not None and pending_change[0] > steps[0][0]:
            amount_changes = tuple(sorted(
                [step for step in amount_changes if step[0] != pending_change[0]] + [tuple(pending_change)]))
    return {
        # The amount of the first month, read now: the edit preview restores
        # the submitted amount on the instance after this call.
        'item': item, 'amount': source.amount, 'currency': source.currency,
        'account': item.payment_account, 'billed_month': billed_month,
        'payment_date': payment_date,
        # R4: the amount changes after the first month, and the first month to confirm.
        'amount_changes': amount_changes,
        'confirmation_month': source.confirmation_start if commitment else None,
        'can_confirm_months': commitment and item.can_require_confirmation,
    }


class AmountScopeRefused(Exception):
    """The amount change of the edit form was refused; the atomic block rolls the save back."""

    def __init__(self, error):
        super().__init__(error)
        self.error = error


@login_required
@require_safe
def transaction_effect(request, pk):
    item = get_object_or_404(Transaction.objects.select_related(
        'category', 'bank_account__bank', 'debit_card__account__bank',
        'credit_card__account__bank'), pk=pk, user=request.user)
    return render(request, 'transactions/effect.html', {
        'effect': financial_effect(item), 'transaction': item,
        'return_url': return_url(request, reverse('transactions:list')),
        'has_schedule': item.is_commitment_source and not item.reward_redemption_id,
    })


def _excessive_schedule(item):
    try:
        validate_occurrences(item)
    except ProjectionLimitExceeded:
        return True
    return False


def _pending_projection_notice(request):
    messages.warning(request, _(
        'The transaction change was saved. Ledger synchronization remains stopped '
        'until the other excessive recurring schedules are reviewed.'
    ))


@login_required
def category_split(request, pk):
    item = get_object_or_404(Transaction, pk=pk, user=request.user, reward_redemption__isnull=True)
    destination = return_url(request, reverse('transactions:update', args=[pk]))
    factory = inlineformset_factory(Transaction, TransactionSplit, form=TransactionSplitForm, formset=BaseTransactionSplitFormSet, extra=2, max_num=20, validate_max=True)
    data = request.POST.copy() if request.method == 'POST' else None
    if data is not None and 'add_split' in data:
        try:
            count = int(data.get('splits-TOTAL_FORMS', '0'))
        except ValueError:
            count = 0
        data['splits-TOTAL_FORMS'] = str(min(max(2, count + 1), 20))
    formset = factory(data, instance=item, prefix='splits', form_kwargs={'user': request.user, 'transaction_type': item.transaction_type})
    if request.method == 'POST' and 'clear_split' in request.POST:
        item.splits.all().delete()
        return redirect(destination)
    if request.method == 'POST' and 'add_split' not in request.POST and formset.is_valid():
        with db_transaction.atomic():
            # A split changes classification only: the parent and its cash
            # projection retain their identifiers and amounts.
            formset.save()
        messages.success(request, _('Category split saved.'))
        return redirect(destination)
    return render(request, 'transactions/split.html', {'transaction': item, 'formset': formset, 'return_url': destination})

class TransactionFormMixin(ReturnContextMixin, LoginRequiredMixin):
    """Shared plumbing for the create/update CBVs (per-user isolation, PRD R3)."""

    model = Transaction
    form_class = TransactionForm
    template_name = 'transactions/form.html'
    success_url = reverse_lazy('transactions:list')

    def get_queryset(self):
        return Transaction.objects.filter(user=self.request.user)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs['user'] = self.request.user
        kwargs['manage_splits'] = (self.request.method != 'POST'
                                  or 'splits-TOTAL_FORMS' in self.request.POST
                                  or 'split_categories' in self.request.POST)
        return kwargs

    def get_initial(self):
        initial = super().get_initial()
        if self.request.GET.get('split') == '1':
            initial['split_categories'] = True
        return initial

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        factory = inlineformset_factory(Transaction, TransactionSplit,
            form=TransactionSplitForm, formset=BaseTransactionSplitFormSet,
            extra=2, max_num=20, validate_max=True)
        data = self.request.POST.copy() if self.request.method == 'POST' else None
        if data is not None and 'add_split' in data:
            try:
                count = int(data.get('splits-TOTAL_FORMS', '0'))
            except ValueError:
                count = 0
            data['splits-TOTAL_FORMS'] = str(min(max(2, count + 1), 20))
        split_selected = (form.data.get('split_categories') if form.is_bound
                          else form.initial.get('split_categories'))
        inactive = form.is_bound and not split_selected
        self.split_formset = factory(None if inactive else data, instance=form.instance,
            queryset=TransactionSplit.objects.none() if inactive else None, prefix='splits',
            form_kwargs={'user': self.request.user, 'allow_type_changes': True})
        return form

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['split_formset'] = self.split_formset
        context['effect'] = getattr(self, 'reviewed_effect', None)
        context['effect_is_preview'] = bool(context['effect'])
        return context

    def get_success_url(self):
        if 'save_another' not in self.request.POST:
            return super().get_success_url()
        # Continue with explicit classification/instrument context only. New
        # title, amount and date remain empty; no source/projection is copied.
        from urllib.parse import urlencode
        item = self.object
        params = {'transaction_type': item.transaction_type, 'category': item.category_id}
        if item.bank_account_id:
            params['account'] = item.bank_account_id
            params['channel'] = item.payment_channel
        elif item.debit_card_id:
            params['debit_card'] = item.debit_card_id
        elif item.credit_card_id:
            params['credit_card'] = item.credit_card_id
        return with_return_url(reverse('transactions:create') + '?' + urlencode(params), self.get_return_url())

    def is_effect_preview(self):
        # Automatic effect previews are read-only by request header, whatever
        # submit name they carry; they must never reach the save path.
        return self.request.headers.get('X-Effect-Preview') == '1'

    def render_effect(self, effect):
        return render(self.request, 'transactions/_financial_effect.html', {
            'effect': effect, 'effect_is_preview': bool(effect), 'effect_incomplete': effect is None,
        })

    @staticmethod
    def unsaved_effect(form):
        """Return the financial effect of the valid unsaved form, with the values that Save records.

        With the From month scope (A9), Save keeps the stored amount and adds
        an amount change. The preview shows the stored amount and the pending
        change, not the new amount as the amount of every month.
        """
        if not form.amount_change:
            return financial_effect(form.instance)
        submitted = form.instance.amount
        form.instance.amount = form.stored_amount
        try:
            return financial_effect(form.instance, pending_change=form.amount_change)
        finally:
            form.instance.amount = submitted

    def form_valid(self, form):
        # Adding a row is a native POST round trip, never a financial save.
        if 'add_split' in self.request.POST and not self.is_effect_preview():
            return self.form_invalid(form)
        split_enabled = form.manage_splits and form.cleaned_data['split_categories']
        if split_enabled:
            self.split_formset.instance = form.instance
            if not self.split_formset.is_valid():
                return self.form_invalid(form)
            allocations = [row.cleaned_data for row in self.split_formset.forms
                           if row.cleaned_data and not row.cleaned_data.get('DELETE')]
            form.instance.category = allocations[0]['category']
        else:
            allocations = []
        if self.is_effect_preview():
            return self.render_effect(self.unsaved_effect(form))
        if 'review_effect' in self.request.POST:
            self.reviewed_effect = self.unsaved_effect(form)
            return self.render_to_response(self.get_context_data(form=form))
        original_pk = form.instance.pk
        try:
            response = self.save_with_ledger(form, allocations)
        except (ProjectionLimitExceeded, AmountScopeRefused) as error:
            # Restore the unsaved identity after a rolled-back create. Keep the
            # bound form and avoid a premature success message on any failure.
            form.instance.pk = original_pk
            form.instance._state.adding = original_pk is None
            self.object = form.instance if original_pk else None
            if isinstance(error, AmountScopeRefused):
                form.instance.amount = form.cleaned_data['amount']
                self.add_scope_errors(form, error.error)
            else:
                form.add_error(None, error)
            return self.form_invalid(form)
        if response.status_code < 300:
            return response
        # One confirmation per save: the effect review link joins the success
        # message instead of adding a second notice to every repeated entry.
        effect_url = with_return_url(reverse('transactions:effect', args=[self.object.pk]), self.get_return_url())
        success = self.get_success_message(form.cleaned_data) or _('Transaction saved.')
        if form.amount_change:
            success = '{} {}'.format(success, _('Amount changed from %(month)s on.') % {
                'month': date_format(form.amount_change[0], 'YEAR_MONTH_FORMAT')})
        messages.success(self.request, format_html(
            '{} <a class="underline" href="{}">{}</a>', success, effect_url, _('Review financial effect'),
        ))
        if getattr(self, 'projection_pending', False):
            _pending_projection_notice(self.request)
        return response

    def save_with_ledger(self, form, allocations):
        with db_transaction.atomic():
            repairing = bool(form.instance.pk and _excessive_schedule(
                self.get_queryset().get(pk=form.instance.pk)))
            try:
                form.instance.full_clean()
            except ValidationError as error:
                for field, values in error.message_dict.items():
                    for value in values:
                        form.add_error(field if field in form.fields else None, value)
                return self.form_invalid(form)
            if form.amount_change:
                # A9: the stored amount keeps applying before the selected month.
                form.instance.amount = form.stored_amount
            response = ModelFormMixin.form_valid(self, form)
            if form.amount_change:
                month, amount = form.amount_change
                try:
                    commitments.change_amount_from(self.object, month, amount, user=self.request.user,
                                                   synchronize=False)
                except ValidationError as error:
                    raise AmountScopeRefused(error) from None
            if form.manage_splits:
                # Match by category so unchanged allocations retain their IDs,
                # including when categories are swapped between editor rows.
                desired = {row['category'].pk: row['amount'] for row in allocations}
                self.object.splits.exclude(category_id__in=desired).delete()
                existing = {row.category_id: row for row in self.object.splits.all()}
                for category_id, amount in desired.items():
                    row = existing.get(category_id)
                    if row is None:
                        TransactionSplit.objects.create(transaction=self.object, category_id=category_id, amount=amount)
                    elif row.amount != amount:
                        row.amount = amount
                        row.save(update_fields=['amount'])
            try:
                sync_user_ledger(self.request.user)
            except ProjectionLimitExceeded:
                if not repairing:
                    raise
                # Permit explicit repairs one source at a time. No projection
                # rows change while another legacy source still blocks sync.
                validate_occurrences(self.get_queryset().get(pk=self.object.pk))
                self.projection_pending = True
        return response

    @staticmethod
    def add_scope_errors(form, error):
        """Put a refused amount change on the scope month, the amount or the form."""
        fields = {'month': 'amount_scope_month', 'amount': 'amount'}
        details = error.error_dict if hasattr(error, 'error_dict') else {'__all__': error.error_list}
        for key, items in details.items():
            form.add_error(fields.get(key), items)

    def form_invalid(self, form):
        if form.manage_splits and form.data.get('split_categories'):
            self.split_formset.is_valid()
        if self.is_effect_preview():
            # Incomplete input shows no effect; field errors stay for the explicit submit.
            return self.render_effect(None)
        return super().form_invalid(form)


# Combined validation must wrap success messaging: an invalid split is no save.
class TransactionCreateView(TransactionFormMixin, SuccessMessageMixin, CreateView):
    """Create a transaction owned by the logged-in user (FR07)."""

    success_message = gettext_lazy('Transaction "%(title)s" created.')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['setup_steps'] = setup_steps(self.request.user, self.request.get_full_path())
        return context

    def get_initial(self):
        initial = super().get_initial()
        kind = self.request.GET.get('transaction_type', '')
        if kind in Transaction.TransactionType.values:
            initial['transaction_type'] = kind
            category_id = self.request.GET.get('category', '')
            if category_id.isdigit():
                from categories.models import Category
                category = Category.objects.filter(user=self.request.user, pk=category_id).first()
                if category and category.transaction_type in (None, '', kind):
                    initial['category'] = category
        if kind != Transaction.TransactionType.INCOME:
            for name, model, channel in (
                ('credit_card', CreditCard, Transaction.PaymentChannel.CREDIT_CARD),
                ('debit_card', DebitCard, Transaction.PaymentChannel.DEBIT_CARD),
            ):
                value = self.request.GET.get(name, '')
                if value.isdigit():
                    card = model.objects.filter(user=self.request.user, account__user=self.request.user, pk=value).first()
                    if card:
                        initial.update({'transaction_type': Transaction.TransactionType.EXPENSE,
                                        'payment_channel': channel, name: card})
                        return initial
        account_id = self.request.GET.get('account', '')
        if account_id.isdigit():
            account = BankAccount.objects.filter(
                user=self.request.user, pk=account_id,
            ).first()
            if account:
                initial.update({
                    'payment_channel': (Transaction.PaymentChannel.PIX
                                        if self.request.GET.get('channel') == 'PIX' and account.pix_enabled
                                        else Transaction.PaymentChannel.ACCOUNT),
                    'bank_account': account,
                })
        return initial


class TransactionDuplicateView(TransactionCreateView):
    """Copy descriptive fields only; a new date and payment are deliberate inputs."""

    def get_source(self):
        if not hasattr(self, '_source'):
            self._source = get_object_or_404(self.get_queryset().filter(
                reward_redemption__isnull=True), pk=self.kwargs['pk'])
        return self._source

    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated:
            self.get_source()
        return super().dispatch(request, *args, **kwargs)

    def get_initial(self):
        source = self.get_source()
        # Never copy the model instance, related payments, split IDs, import
        # provenance or generated source links. Scheduling resets to one-off.
        return {name: getattr(source, name) for name in (
            'title', 'amount', 'transaction_type', 'category', 'notes')}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        source = self.get_source()
        context['duplicate_source'] = source
        # A split source becomes a single-category copy; say so explicitly.
        context['duplicate_split_count'] = source.splits.count()
        return context

class TransactionUpdateView(TransactionFormMixin, SuccessMessageMixin, UpdateView):
    """Update one of the logged-in user's own transactions (FR08)."""

    success_message = gettext_lazy('Transaction "%(title)s" updated.')

    def get_queryset(self):
        return super().get_queryset().filter(reward_redemption__isnull=True)

class TransactionDeleteView(ReturnContextMixin, LoginRequiredMixin, DeleteView):
    """Delete a transaction with confirmation (FR09)."""

    model = Transaction
    template_name = 'transactions/confirm_delete.html'
    context_object_name = 'transaction'
    success_url = reverse_lazy('transactions:list')

    def get_queryset(self):
        return Transaction.objects.filter(user=self.request.user, reward_redemption__isnull=True)

    def form_valid(self, form):
        title = self.object.title
        with db_transaction.atomic():
            repairing = _excessive_schedule(self.object)
            response = super().form_valid(form)
            try:
                sync_user_ledger(self.request.user)
            except ProjectionLimitExceeded:
                if not repairing:
                    raise
                _pending_projection_notice(self.request)
        messages.success(
            self.request,
            _('Transaction "%(title)s" deleted.') % {'title': title},
        )
        return response


class QuickTransactionView(TransactionCreateView):
    """Record a transaction from the short form of the list (docs/apps/transactions.md#quick-add)."""

    http_method_names = ['post', 'options']

    @property
    def scripted(self):
        return self.request.headers.get('X-Quick-Add') == '1'

    @property
    def wants_full_form(self):
        return 'quick_more' in self.request.POST

    def get_form_class(self):
        return TransactionForm if self.wants_full_form else QuickTransactionForm

    def get_initial(self):
        if self.wants_full_form:
            return full_form_values(self.request.POST)
        return super().get_initial()

    def post(self, request, *args, **kwargs):
        if self.wants_full_form:
            # "More options" only carries the typed values. The full form opens
            # unbound, with no errors, and nothing is saved until its own Save.
            self.object = None
            request.method = 'GET'
            return self.render_to_response(self.get_context_data())
        return super().post(request, *args, **kwargs)

    def render_quick(self, form, saved=None):
        return render(self.request, 'transactions/_quick_add.html', {'form': form, 'saved': saved})

    def form_invalid(self, form):
        return self.render_quick(form) if self.scripted else super().form_invalid(form)

    def form_valid(self, form):
        if not self.scripted:
            return super().form_valid(form)
        instrument = self.request.POST.get('instrument', '')
        try:
            response = self.save_with_ledger(form, [])
        except ProjectionLimitExceeded as error:
            form.instance.pk = None
            form.instance._state.adding = True
            form.add_error(None, error)
            return self.render_quick(form)
        if response.status_code < 300:
            return response
        fresh = QuickTransactionForm(user=self.request.user, initial=quick_initial(self.request.user, instrument))
        return self.render_quick(fresh, saved=self.object)


class TransactionRowEditView(TransactionFormMixin, UpdateView):
    """Edit the title, date, amount and category of one row (docs/apps/transactions.md#row-edit).

    The form is ``TransactionForm`` with the stored values of every other
    field, so the row follows the rules of the full form. The amount of a
    recurring source with past months needs a scope, and a split must keep its
    sum: those fields stay locked here and open in the full form.
    """

    http_method_names = ['get', 'post', 'options']
    EDITABLE = ('title', 'amount', 'date', 'category')

    def get_queryset(self):
        return super().get_queryset().filter(reward_redemption__isnull=True)

    def stored_values(self, item):
        values = model_to_dict(item, fields=TransactionForm.Meta.fields)
        for name in ('date', 'fixed_until'):
            values[name] = values[name].isoformat() if values[name] else ''
        return {name: '' if value is None else ('on' if value is True else value)
                for name, value in values.items() if value is not False}

    def row_form(self, item, data=None):
        form_data = None
        if data is not None:
            form_data = QueryDict(mutable=True)
            form_data.update(self.stored_values(item))
            probe = TransactionForm(user=self.request.user, instance=item)
            for name in self.editable(item, probe):
                form_data[name] = data.get(name, '')
        form = TransactionForm(form_data, user=self.request.user, instance=item, auto_id=f'row{item.pk}_%s')
        form.fields['title'].widget.attrs['autofocus'] = True
        form.row_fields = [form[name] for name in self.editable(item, form)]
        form.amount_locked = 'amount' not in self.editable(item, form)
        form.category_locked = 'category' not in self.editable(item, form)
        return form

    def editable(self, item, form):
        split = item.splits.exists()
        locked = {'amount'} if split or form.amount_scope_available else set()
        if split:
            locked.add('category')
        return [name for name in self.EDITABLE if name not in locked]

    def row_origin(self):
        """Return the local list address that the row belongs to, with its filters."""
        current = urlsplit(self.request.headers.get('HX-Current-URL', ''))
        if current.path == reverse('transactions:list'):
            return current.path + (f'?{current.query}' if current.query else '')
        return reverse('transactions:list')

    def render_row(self, item_pk, *, focus=False):
        item = Transaction.objects.filter(user=self.request.user).select_related(
            'category', 'bank_account__bank', 'debit_card__account__bank', 'credit_card__account__bank',
            'reward_redemption__target_account',
        ).prefetch_related('splits__category').with_schedule_flags().get(pk=item_pk)
        lister = TransactionListView()
        lister.request = self.request
        lister._current_amounts([item])
        return render(self.request, 'transactions/_row.html',
                      {'transaction': item, 'row_origin': self.row_origin(), 'focus_edit': focus})

    def render_editor(self, item, form):
        return render(self.request, 'transactions/_row_edit.html',
                      {'transaction': item, 'form': form, 'row_origin': self.row_origin()})

    def get(self, request, *args, **kwargs):
        item = self.get_object()
        if request.GET.get('cancel') == '1':
            return self.render_row(item.pk, focus=True)
        return self.render_editor(item, self.row_form(item))

    def post(self, request, *args, **kwargs):
        item = self.get_object()
        self.object = item
        form = self.row_form(item, request.POST)
        if not form.is_valid():
            return self.render_editor(self.get_object(), form)
        try:
            response = self.save_with_ledger(form, [])
        except ProjectionLimitExceeded as error:
            form.add_error(None, error)
            return self.render_editor(self.get_object(), form)
        if response.status_code < 300:
            return self.render_editor(self.get_object(), form)
        return self.render_row(item.pk, focus=True)
