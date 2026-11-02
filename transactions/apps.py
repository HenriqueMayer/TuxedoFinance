from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class TransactionsConfig(AppConfig):
    name = 'transactions'
    verbose_name = _('Transactions')

    def ready(self):
        # Changes of ledger inputs make the next page load synchronize
        # (transactions.ledger_state).
        from transactions import ledger_state

        ledger_state.connect()
