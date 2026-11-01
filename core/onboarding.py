# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Owned setup links; inspecting prerequisites never creates financial data."""
from django.urls import reverse
from django.utils.translation import gettext as _

from banking.models import Bank, BankAccount
from categories.models import Category
from core.navigation import with_return_url


def setup_steps(user, origin):
    steps = []
    for model, route, label in (
        (Bank, 'banking:create', _('Add a bank')),
        (BankAccount, 'banking:account_create', _('Add a bank account')),
        (Category, 'categories:create', _('Add a category')),
    ):
        if not model.objects.filter(user=user).exists():
            steps.append({'label': label, 'url': with_return_url(reverse(route), origin)})
    return steps
