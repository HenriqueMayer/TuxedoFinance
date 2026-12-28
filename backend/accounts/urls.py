"""The operations of django-allauth that the client uses, and no other.

They answer in the format of allauth: see "Sign-in" in the API page.
"""

from allauth.headless.account import views as account
from allauth.headless.constants import Client
from allauth.headless.mfa import views as second_factor
from django.urls import path

from config.http import strict_body

OPERATIONS = {
    "login": account.LoginView,
    "signup": account.SignupView,
    "code": second_factor.AuthenticateView,
    "confirm-password": account.ReauthenticateView,
    "password": account.ChangePasswordView,
    "second-factor": second_factor.ManageTOTPView,
    "recovery-codes": second_factor.ManageRecoveryCodesView,
}

urlpatterns = [
    path(name, strict_body(view.as_api_view(client=Client.BROWSER)), name=f"auth-{name}")
    for name, view in OPERATIONS.items()
]
