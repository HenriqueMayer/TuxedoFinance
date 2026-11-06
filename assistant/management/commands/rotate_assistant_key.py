# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Rotate the key that encrypts the stored API keys (docs/v2/assistant.md).

The command adds a new active key to the key file and encrypts every stored
credential again with it. The earlier key ids stay in the file, so a credential
that a failure left behind still decrypts.

It never prints key material. The report holds counts and provider names only.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from assistant import credentials, keys
from assistant.models import ProviderCredential


class Command(BaseCommand):
    help = 'Encrypt the stored assistant API keys again with a new key.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run', action='store_true',
            help='Report what would change. It writes no key and no row.',
        )

    def handle(self, *args, **options):
        dry_run = bool(options['dry_run'])
        total = ProviderCredential.objects.count()
        if dry_run:
            return self._report_plan(total)
        # One transaction: either every credential uses the new key id, or the
        # database keeps the previous rows. The new key stays in the file after
        # a rollback, which is safe, because no row refers to it.
        with transaction.atomic():
            key_id = keys.add_key()
            changed, failed = self._reencrypt(key_id)
        self.stdout.write(f'Active key id length: {len(key_id)} characters.')
        self.stdout.write(f'Credentials re-encrypted: {changed} of {total}.')
        if failed:
            raise CommandError(
                f'{len(failed)} credential(s) could not be read: {", ".join(sorted(failed))}. '
                'Their owners must enter the API key again.'
            )

    def _report_plan(self, total):
        try:
            active = keys.active_key_id()
        except keys.KeyFileError as error:
            self.stdout.write(f'Key file state: {error.code}.')
            active = ''
        if active:
            self.stdout.write(f'Known key ids: {len(keys.known_key_ids())}.')
        self.stdout.write(f'Credentials to re-encrypt: {total}.')
        self.stdout.write('Dry run: no key and no row was written.')

    def _reencrypt(self, key_id):
        changed = 0
        failed = set()
        for credential in ProviderCredential.objects.select_for_update().order_by('pk'):
            try:
                plaintext = credentials.load_api_key(credential)
            except keys.KeyFileError as error:
                # A credential that the file cannot decrypt keeps its row, so
                # the page still shows that a key exists and can be replaced.
                failed.add(f'{credential.provider}:{error.code}')
                continue
            credential.key_id, credential.ciphertext = keys.encrypt_secret(
                plaintext, user_id=credential.owner_id, credential_id=credential.pk,
            )
            del plaintext
            credential.save(update_fields=['key_id', 'ciphertext', 'updated_at'])
            changed += 1
        if changed and keys.active_key_id() != key_id:  # pragma: no cover - defensive
            raise CommandError('The active key changed during the rotation.')
        return changed, failed
