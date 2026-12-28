"""The operations of django-allauth that the client uses, and no other.

They answer in the format of allauth: see "Sign-in" in the API page.
"""

from allauth.headless.account import views as account
from allauth.headless.constants import Client
from allauth.headless.mfa import views as second_factor
from django.conf import settings
from django.http import JsonResponse
from django.urls import path
from django.utils.translation import gettext as _

from config.http import strict_body


class SecondFactorView(second_factor.ManageTOTPView):
    """The second factor, which stays on where the installation requires it."""

    def delete(self, request, *args, **kwargs):
        if settings.REQUIRE_SECOND_FACTOR:
            message = _("This installation requires the second factor.")
            return JsonResponse(
                {"status": 403, "errors": [{"message": message, "code": "required"}]}, status=403
            )
        return super().delete(request, *args, **kwargs)


OPERATIONS = {
    "login": account.LoginView,
    "signup": account.SignupView,
    "code": second_factor.AuthenticateView,
    "confirm-password": account.ReauthenticateView,
    "password": account.ChangePasswordView,
    "second-factor": SecondFactorView,
    "recovery-codes": second_factor.ManageRecoveryCodesView,
}

urlpatterns = [
    path(name, strict_body(view.as_api_view(client=Client.BROWSER)), name=f"auth-{name}")
    for name, view in OPERATIONS.items()
]
