"""What this installation changes in django-allauth.

allauth has the rules of the sign-in, of the second factor and of the new
password. The operations that it answers are listed in ``accounts.urls``.
"""

from allauth.account.adapter import DefaultAccountAdapter
from allauth.headless.adapter import DefaultHeadlessAdapter
from allauth.mfa.adapter import DefaultMFAAdapter
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from config import secret_box

SECOND_FACTOR = "second-factor"


def signup_is_open():
    """Say if somebody can create a user: without a setting, only the first one can."""
    if settings.ALLOW_SIGNUPS is None:
        return not get_user_model().objects.exists()
    return settings.ALLOW_SIGNUPS


class AccountAdapter(DefaultAccountAdapter):
    def is_open_for_signup(self, request):
        return signup_is_open()

    def send_mail(self, template_prefix, email, context):
        """Send nothing: the application makes no outside call."""


class SecondFactorAdapter(DefaultMFAAdapter):
    def encrypt(self, text):
        return secret_box.seal(text, SECOND_FACTOR)

    def decrypt(self, encrypted_text):
        try:
            return secret_box.unseal(encrypted_text, SECOND_FACTOR)
        except secret_box.SecretLost:
            raise ValidationError(
                _(
                    "The key of the second factor is missing. Remove the second factor with the command of the installation."
                )
            ) from None

    def get_totp_label(self, user):
        return user.get_username()


class HeadlessAdapter(DefaultHeadlessAdapter):
    def populate_response_meta(self, request, meta):
        """Add the picture that the application of codes reads."""
        if "totp_url" in meta:
            meta["totp_svg"] = SecondFactorAdapter().build_totp_svg(meta["totp_url"])
