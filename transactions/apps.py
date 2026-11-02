from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _


class TransactionsConfig(AppConfig):
    name = 'transactions'
    verbose_name = _('Transactions')

    def ready(self):
        # Writes, sign-in and migrate keep the derived ledger rows current;
        # page loads only read them (transactions.ledger_state).
        from django.db.models.signals import post_migrate

        from transactions import ledger_state

        ledger_state.connect()
        post_migrate.connect(ledger_state.synchronize_outdated_rules, sender=self,
                             dispatch_uid='ledger-outdated-rules')
