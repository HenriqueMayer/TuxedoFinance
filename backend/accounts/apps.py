from django.apps import AppConfig


class AccountsConfig(AppConfig):
    name = "accounts"

    def ready(self):
        from django.db.models.signals import pre_migrate

        from accounts import events
        from accounts.old_database import refuse_version_2

        events.connect()
        pre_migrate.connect(refuse_version_2, sender=self, dispatch_uid="accounts-old-database")
