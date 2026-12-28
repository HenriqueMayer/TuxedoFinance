"""Replace the key of the stored secrets, and encrypt each secret again."""

from allauth.mfa.models import Authenticator
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.adapters import SECOND_FACTOR
from config import secret_box
from connections.models import Connection

#: The fields of ``Authenticator.data`` that hold a secret.
FIELDS = ("secret", "seed")


class Command(BaseCommand):
    help = "Replace the key of the stored secrets. The old key is removed when every secret opens with the new one."

    def handle(self, *args, **options):
        secret_box.add_key()
        changed = 0
        try:
            with transaction.atomic():
                for item in Authenticator.objects.select_for_update():
                    for field in FIELDS:
                        if field in item.data:
                            text = secret_box.unseal(item.data[field], SECOND_FACTOR)
                            item.data[field] = secret_box.seal(text, SECOND_FACTOR)
                            changed += 1
                    item.save(update_fields=["data"])
                for item in Connection.objects.select_for_update():
                    for field, value in item.secrets.items():
                        text = secret_box.unseal(value, item.context(field))
                        item.secrets[field] = secret_box.seal(text, item.context(field))
                        changed += 1
                    item.save(update_fields=["secrets"])
        except secret_box.SecretLost:
            raise CommandError(
                "One secret does not open with the keys of the file. Nothing changed, and the old key stays."
            ) from None
        secret_box.drop_old_keys()
        self.stdout.write(f"New key. Secrets encrypted again: {changed}.")
