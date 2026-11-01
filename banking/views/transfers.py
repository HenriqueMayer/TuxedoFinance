# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Transfers between owned accounts."""

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _
from banking.forms import BankTransferForm
from banking.models import BankTransfer
from banking.services import create_transfer, update_transfer, delete_transfer
from .base import OperationFormMixin, OwnedDeleteView


class BankTransferCreateView(OperationFormMixin):
    form_class = BankTransferForm
    form_title = _('Transfer between my accounts')

    def form_valid(self, form):
        if self.request.POST.get('action') == 'preview':
            return self.render_to_response(self.get_context_data(form=form, transfer_effect=form.cleaned_data))
        try:
            transfer = create_transfer(user=self.request.user, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, format_html('{} <a href="{}">{}</a>',
            _('Transfer recorded without changing income or expenses.'),
            reverse('banking:transfer_update', args=[transfer.pk]), _('Review transfer')))
        return super().form_valid(form)


class BankTransferUpdateView(OperationFormMixin):
    form_class = BankTransferForm
    form_title = _('Edit own transfer')

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        self.object = get_object_or_404(BankTransfer, user=self.request.user, pk=self.kwargs['pk'])
        kwargs['instance'] = self.object
        kwargs['initial'] = {}
        return kwargs

    def form_valid(self, form):
        if self.request.POST.get('action') == 'preview':
            return self.render_to_response(self.get_context_data(form=form, transfer_effect=form.cleaned_data))
        try:
            update_transfer(user=self.request.user, transfer=self.object, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
            return self.form_invalid(form)
        messages.success(self.request, _('Transfer updated. Both account movements were reconciled.'))
        return super().form_valid(form)


class BankTransferDeleteView(OwnedDeleteView):
    model = BankTransfer

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['delete_message'] = _('Deleting this transfer reverses both account movements. Income and expenses are unchanged.')
        return context

    def form_valid(self, form):
        try:
            delete_transfer(user=self.request.user, transfer=self.object)
        except ValidationError as error:
            messages.error(self.request, ' '.join(error.messages))
        else:
            messages.success(self.request, _('Transfer deleted. Both account movements were reversed.'))
        return redirect(self.get_return_url())
