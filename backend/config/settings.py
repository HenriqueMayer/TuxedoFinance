"""Django settings of the Tuxedo Finance backend.

The backend serves a JSON API under ``/api/`` and the built React client for
every other path. Installation values come from the environment or from the
file named by ``TUXEDO_ENV_FILE`` (default: ``backend/.env``).
"""

import os
import sys
import tempfile
import zoneinfo
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from django.utils.csp import CSP
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

# Process variables take priority over the file, so CI and Docker stay explicit.
load_dotenv(dotenv_path=Path(os.environ.get("TUXEDO_ENV_FILE", BASE_DIR / ".env")), override=False)


def env_flag(name, default):
    return os.environ.get(name, default).strip().lower() in {"1", "true", "yes", "on"}


DEBUG = env_flag("DEBUG", "False")
# Without a value, the first user can be created and then sign-up closes.
ALLOW_SIGNUPS = (
    env_flag("ALLOW_SIGNUPS", "") if os.environ.get("ALLOW_SIGNUPS", "").strip() else None
)
HTTPS = env_flag("HTTPS", "False")
# Without a value, it follows HTTPS: then other devices reach the installation.
REQUIRE_SECOND_FACTOR = env_flag("TUXEDO_REQUIRE_SECOND_FACTOR", "") or (
    HTTPS and not os.environ.get("TUXEDO_REQUIRE_SECOND_FACTOR", "").strip()
)
# The number of proxies in front of the application. The address of a visitor is
# read from X-Forwarded-For only behind a proxy: without one, the visitor writes
# that header.
ALLAUTH_TRUSTED_PROXY_COUNT = int(
    os.environ.get("TUXEDO_PROXIES", "").strip() or (1 if HTTPS else 0)
)
# Attempts to sign in or sign up, for each address. The browser journeys raise
# it, because they create many users from one address.
AUTH_THROTTLE = os.environ.get("TUXEDO_AUTH_THROTTLE", "10/m").strip()

# The bank services that this installation uses (``connections.adapters``). Without
# one, nothing calls outside.
BANK_SERVICES = [
    name.strip() for name in os.environ.get("TUXEDO_BANK_SERVICES", "").split(",") if name.strip()
]

SECRET_KEY = os.environ.get("SECRET_KEY", "").strip()
if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY must be set in the environment.")
if SECRET_KEY.startswith(("replace-with-", "django-insecure")):
    raise ImproperlyConfigured("SECRET_KEY is an example. Generate a private value.")

ALLOWED_HOSTS = [
    host.strip()
    for host in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "allauth",
    "allauth.account",
    "allauth.headless",
    "allauth.mfa",
    "allauth.usersessions",
    "ninja",
    "accounts",
    "backups",
    "banking",
    "connections",
    "ledger",
    "investments",
    "planning",
    "reports",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "config.http.private_answers",
    "django.middleware.csp.ContentSecurityPolicyMiddleware",
    # Serves the built client; security and CSP headers above apply to its files.
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "config.sessions.SessionMiddleware",
    "django.middleware.locale.LocaleMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "config.sessions.session_limits",
    "allauth.account.middleware.AccountMiddleware",
    "config.once.one_action",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

# Each installation owns its data directory. The default keeps development data
# inside the ignored ``backend/var/`` folder.
DATA_DIR = Path(os.environ.get("TUXEDO_DATA_DIR", BASE_DIR / "var"))
DATA_DIR.mkdir(parents=True, exist_ok=True)

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "db.sqlite3",
        "OPTIONS": {
            # ``secure_delete`` writes over what is deleted, so a copy of the
            # file does not have it.
            "init_command": "PRAGMA journal_mode=WAL;PRAGMA synchronous=NORMAL;"
            "PRAGMA secure_delete=ON;",
            "timeout": 20,
            "transaction_mode": "IMMEDIATE",
        },
    }
}

# The count of the attempts to sign in, and the codes that were already used.
# Every server process reads the same table (``accounts.migrations``).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.db.DatabaseCache",
        "LOCATION": "accounts_attempts",
    }
}

# The key of the stored secrets (``config.secret_box``). It is not in the data
# folder, so a copy of the data does not have it.
KEY_FILE = Path(os.environ.get("TUXEDO_KEY_FILE", BASE_DIR / "keys" / "secrets.key"))

# The encrypted backups (``backups.services``). Best on another disk.
BACKUP_DIR = Path(os.environ.get("TUXEDO_BACKUP_DIR", BASE_DIR / "backup-files"))

# Sign-in, second factor and new password: django-allauth, with the operations
# of ``accounts.urls``. Nothing sends an e-mail.
HEADLESS_ONLY = True
HEADLESS_CLIENTS = ("browser",)
HEADLESS_ADAPTER = "accounts.adapters.HeadlessAdapter"
ACCOUNT_ADAPTER = "accounts.adapters.AccountAdapter"
ACCOUNT_LOGIN_METHODS = {"username"}
ACCOUNT_SIGNUP_FIELDS = ["username*", "email", "password1*"]
ACCOUNT_EMAIL_VERIFICATION = "none"
ACCOUNT_RATE_LIMITS = {
    "login_failed": f"{AUTH_THROTTLE}/ip,10/5m/key",
    "signup": f"{AUTH_THROTTLE}/ip",
}
MFA_ADAPTER = "accounts.adapters.SecondFactorAdapter"
MFA_SUPPORTED_TYPES = ["totp", "recovery_codes"]
MFA_ALLOW_UNVERIFIED_EMAIL = True
MFA_RECOVERY_CODES_SHOW_ONCE = True
MFA_TOTP_ISSUER = "Tuxedo Finance"
MFA_TOTP_TOLERANCE = 1  # The code of before and the next one: clocks differ.
EMAIL_BACKEND = "django.core.mail.backends.dummy.EmailBackend"

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# The client sends its language in Accept-Language. The server translates only
# validation and domain messages.
LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("pt-br", "Português (Brasil)")]
LOCALE_PATHS = [BASE_DIR / "locale"]
USE_I18N = True

# The financial time zone. ``config.clock`` reads today's date in this zone.
# Stored datetimes stay in UTC.
TIME_ZONE = os.environ.get("TUXEDO_TIME_ZONE", "America/Sao_Paulo").strip()
try:
    zoneinfo.ZoneInfo(TIME_ZONE)
except (zoneinfo.ZoneInfoNotFoundError, ValueError) as error:
    raise ImproperlyConfigured(
        f"TUXEDO_TIME_ZONE must be an IANA time zone name, for example "
        f"America/Sao_Paulo or UTC. {TIME_ZONE!r} is not a known time zone."
    ) from error
USE_TZ = True

# The built client. WhiteNoise serves its files from the site root; the
# fallback view in ``config.urls`` returns ``index.html`` for client routes.
CLIENT_DIR = Path(os.environ.get("TUXEDO_CLIENT_DIR", BASE_DIR.parent / "web" / "dist"))
WHITENOISE_ROOT = CLIENT_DIR if CLIENT_DIR.is_dir() else None
# In development a new build is served without a restart. In production the
# files are listed once at startup.
WHITENOISE_AUTOREFRESH = DEBUG
STATIC_URL = "static/"

# Scripts and styles come only from this installation. Inline style attributes
# stay allowed because the client positions windows and charts with them.
SECURE_CSP = {
    "default-src": [CSP.SELF],
    "script-src": [CSP.SELF],
    "style-src": [CSP.SELF, CSP.UNSAFE_INLINE],
    "font-src": [CSP.SELF],
    "img-src": [CSP.SELF, "data:"],
    "connect-src": [CSP.SELF],
    "object-src": [CSP.NONE],
    "base-uri": [CSP.SELF],
    "form-action": [CSP.SELF],
    "frame-ancestors": [CSP.NONE],
}

SESSION_ENGINE = "config.sessions"
SESSION_COOKIE_SECURE = HTTPS
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SECURE = HTTPS
CSRF_COOKIE_SAMESITE = "Lax"
SECURE_SSL_REDIRECT = HTTPS
SECURE_HSTS_SECONDS = 31536000 if HTTPS else 0
# Only this name: the other names of the domain can belong to other services.
SECURE_HSTS_INCLUDE_SUBDOMAINS = False
SECURE_HSTS_PRELOAD = False
if HTTPS:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Tests hash passwords with a fast algorithm and log only errors, so a run
# stays short and its output shows failures only.
TESTING = len(sys.argv) > 1 and sys.argv[1] == "test"
if TESTING:
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
    CACHES["default"] = {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
    KEY_FILE = Path(tempfile.mkdtemp(prefix="tuxedo-test-")) / "secrets.key"
    BACKUP_DIR = KEY_FILE.parent / "backups"

LOG_LEVEL = "ERROR" if TESTING else os.environ.get("LOG_LEVEL", "INFO").upper()
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"app": {"format": "[{asctime}] {levelname} {name}: {message}", "style": "{"}},
    # The level is on the handler: records that propagate from Django's own
    # loggers do not pass through the level of the root logger.
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "app", "level": LOG_LEVEL}
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
}
