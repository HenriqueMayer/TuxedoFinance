# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Mark the ledger stale when a ledger input changes (2.0.0 plan, R3 step A).

Page loads call ``transactions.services.ensure_ledger_current``. It
synchronizes at most once each financial day, so each saved or deleted row of
a ledger input must make the next page load synchronize again. The receivers
below call ``mark_ledger_stale`` for the owner of the row, in the database
transaction of the change: a rolled-back change leaves the state unchanged.

``WATCHED_MODELS`` lists the models whose rows ``sync_user_ledger``,
``build_projection_plan`` and ``banking.services.sync_redemption_iof_transaction``
read to derive movements and invoices. The guide
(docs/apps/transactions.md#invalidation) lists the fields that each model
contributes. Synchronization writes ``BankMovement`` and ``CardInvoice``
itself, so they are not watched.

Limits:

* Queryset ``update()``, ``bulk_create()``, ``bulk_update()``, raw SQL,
  historical models in data migrations and direct database edits send no
  signals. After such a change, run ``manage.py reconcile_ledger``.
* A receiver marks the owner of the changed row (``user_id``). A legacy row
  that refers to an instrument of another user is not followed.
"""
from django.db.models.signals import post_delete, post_save

from banking.models import (
    BankAccount, CardInvoiceCredit, CreditCard, DebitCard, InvoicePayment, LoyaltyEntry, RewardRedemption,
)
from transactions.models import Transaction
from transactions.services import mark_ledger_stale


WATCHED_MODELS = (
    Transaction, BankAccount, DebitCard, CreditCard, CardInvoiceCredit, LoyaltyEntry, RewardRedemption,
    InvoicePayment,
)


def ledger_input_changed(sender, instance, **kwargs):
    """Receive ``post_save`` and ``post_delete`` of a watched model.

    A fixture load (``raw=True``) changes inputs too, so it also marks.
    """
    mark_ledger_stale(instance.user_id)


def connect():
    """Connect the receivers; ``TransactionsConfig.ready`` calls this once."""
    for model in WATCHED_MODELS:
        label = model._meta.label_lower
        post_save.connect(ledger_input_changed, sender=model, dispatch_uid=f'ledger-input-saved:{label}')
        post_delete.connect(ledger_input_changed, sender=model, dispatch_uid=f'ledger-input-deleted:{label}')
