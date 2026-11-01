"""First-entry guidance reflects only the current owner's missing setup."""
from urllib.parse import parse_qs, urlsplit

from django.contrib.auth import get_user_model
from django.test import TestCase

from banking.models import Bank, BankAccount
from categories.models import Category
from core.onboarding import setup_steps


class SetupStepsTests(TestCase):
    def test_existing_foreign_setup_does_not_complete_own_setup_or_write_records(self):
        user = get_user_model().objects.create_user('setup-owner')
        other = get_user_model().objects.create_user('setup-other')
        bank = Bank.objects.create(user=other, name='Private bank')
        BankAccount.objects.create(user=other, bank=bank, name='Private account')
        before = (Bank.objects.count(), BankAccount.objects.count(), Category.objects.count())
        steps = setup_steps(user, '/transactions/create/?kind=expense')
        self.assertEqual([urlsplit(row['url']).path for row in steps], ['/banking/create/', '/banking/accounts/create/'])
        for step in steps:
            self.assertEqual(parse_qs(urlsplit(step['url']).query)['next'], ['/transactions/create/?kind=expense'])
        self.assertEqual((Bank.objects.count(), BankAccount.objects.count(), Category.objects.count()), before)
        own_bank = Bank.objects.create(user=user, name='Own bank')
        BankAccount.objects.create(user=user, bank=own_bank, name='Own account')
        self.assertEqual(setup_steps(user, '/dashboard/'), [])

    def test_missing_categories_and_untrusted_origin_remain_explicit(self):
        user = get_user_model().objects.create_user('empty-setup')
        Category.objects.filter(user=user).delete()
        steps = setup_steps(user, '//external.example/')
        self.assertEqual(len(steps), 3)
        self.assertTrue(all('next=' not in row['url'] for row in steps))
