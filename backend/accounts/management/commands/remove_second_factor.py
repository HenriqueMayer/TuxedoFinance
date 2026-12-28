"""Remove the second factor of a user who lost the phone and the recovery codes."""

from allauth.mfa.models import Authenticator
from allauth.usersessions.models import UserSession
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts import events
from accounts.models import SecurityEvent


class Command(BaseCommand):
    help = "Remove the second factor of a user, and end the sessions. The password stays."

    def add_arguments(self, parser):
        parser.add_argument("username")

    @transaction.atomic
    def handle(self, *args, username, **options):
        user = get_user_model().objects.filter(username=username).first()
        if user is None:
            raise CommandError(f"There is no user {username!r}.")
        removed, _ = Authenticator.objects.filter(user=user).delete()
        if not removed:
            self.stdout.write(f"{username} has no second factor.")
            return
        for session in UserSession.objects.filter(user=user):
            session.end()
        events.record(user, SecurityEvent.Kind.SECOND_FACTOR_OFF)
        self.stdout.write(
            f"The second factor of {username} was removed. Sign in and add a new one."
        )
