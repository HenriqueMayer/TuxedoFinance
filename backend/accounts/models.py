from django.conf import settings
from django.db import models
from django.utils import translation

DATE_FORMAT_CHOICES = [("DMY", "DD/MM/YYYY"), ("MDY", "MM/DD/YYYY")]
# The decimal separator names the format: a comma with a point for thousands,
# or a point with a comma for thousands.
NUMBER_FORMAT_CHOICES = [("COMMA", "1.234,56"), ("POINT", "1,234.56")]

# The blocks that Home can show. The owner chooses which ones and their order.
HOME_BLOCKS = ("left", "spending", "due", "worth", "goals")


def default_number_format():
    """Return the number format of the active language: a new owner reads and types it."""
    return "COMMA" if (translation.get_language() or "").startswith("pt") else "POINT"


def default_home_blocks():
    return list(HOME_BLOCKS)


class UserPreference(models.Model):
    """Presentation preferences of one user.

    They change how dates and numbers are shown, never the date or the amount of a
    financial record.
    """

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="preferences"
    )
    date_format = models.CharField(max_length=3, choices=DATE_FORMAT_CHOICES, default="DMY")
    #: How numbers are written and read: 1.234,56 (COMMA) or 1,234.56 (POINT).
    number_format = models.CharField(
        max_length=5, choices=NUMBER_FORMAT_CHOICES, default=default_number_format
    )
    #: The shown blocks of Home, in order. A block that is not listed is hidden.
    home_blocks = models.JSONField(default=default_home_blocks)

    def __str__(self):
        return self.user.username

    @classmethod
    def for_user(cls, user):
        preference, _ = cls.objects.get_or_create(user=user)
        return preference


class SavedAnswer(models.Model):
    """The answer of an action that worked, by the key of its form (``config.once``).

    A repeated request gets this answer. It is deleted after one day.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="saved_answers"
    )
    key = models.CharField(max_length=64)
    #: A digest of the method, the address and the body of the request.
    request = models.CharField(max_length=64)
    status = models.PositiveSmallIntegerField()
    content_type = models.CharField(max_length=100, blank=True)
    body = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "key"], name="accounts_unique_answer_key")
        ]


class SecurityEvent(models.Model):
    """One thing that happened to the access of a user (``accounts.events``)."""

    class Kind(models.TextChoices):
        SIGN_IN = "SIGN_IN"
        WRONG_PASSWORD = "WRONG_PASSWORD"
        WRONG_CODE = "WRONG_CODE"
        NEW_PASSWORD = "NEW_PASSWORD"
        SECOND_FACTOR_ON = "SECOND_FACTOR_ON"
        SECOND_FACTOR_OFF = "SECOND_FACTOR_OFF"
        NEW_CODES = "NEW_CODES"
        SESSIONS_ENDED = "SESSIONS_ENDED"
        NEW_BACKUP_CODE = "NEW_BACKUP_CODE"
        RECORDS_EXPORTED = "RECORDS_EXPORTED"
        BANK_CONNECTED = "BANK_CONNECTED"
        BANK_REMOVED = "BANK_REMOVED"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="security_events"
    )
    kind = models.CharField(max_length=20, choices=Kind.choices)
    at = models.DateTimeField(auto_now_add=True)
    #: Empty for a command on the computer of the installation.
    ip = models.GenericIPAddressField(null=True)
    user_agent = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-pk"]
