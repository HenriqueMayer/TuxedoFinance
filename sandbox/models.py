"""Explicitly saved, private planning inputs; never financial ledger records."""
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class ScenarioDraft(models.Model):
    class Kind(models.TextChoices):
        BUDGET = 'budget', _('Monthly plan')
        YIELD = 'yield', _('Yield simulation')
        CASH_FLOW = 'cash_flow', _('Cash flow plan')

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='scenario_drafts')
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-pk']

    def __str__(self):
        return self.name


class CashCapture(models.Model):
    """Short-lived evidence for an unsaved cash plan; never a ledger record.

    The form carries only a signed reference to this row. Saved plans keep
    their own copy of the snapshot, so pruning old captures never changes a
    saved draft.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='cash_captures')
    key = models.UUIDField(unique=True, editable=False)
    identity = models.CharField(max_length=64)
    payload = models.JSONField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        indexes = [models.Index(fields=['user', 'created_at'], name='sandbox_capture_user_created'),
                   models.Index(fields=['user', 'identity'], name='sandbox_capture_user_identity')]

    def __str__(self):
        return f'{self.user_id}:{self.key}'
