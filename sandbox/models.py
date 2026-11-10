"""Explicitly saved, private planning inputs; never financial ledger records."""
from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class ScenarioDraft(models.Model):
    """A saved scenario. ``sandbox.scenarios`` loads, upgrades and calculates its payload.

    ``schema_version`` copies the version of the payload, so a query can find
    old shapes without reading the JSON. ``revision`` starts at 1; the scenario
    editor of package 4.3b will compare it to find a stale save (D4-24). The
    current draft views do not read it. ``base_month`` is the first
    month of the scenario, or ``None`` when the saved input has no valid month.
    Migration ``0005_scenario_versions`` fills these fields and never changes a
    payload (docs/apps/sandbox.md#scenario-registry).
    """

    class Kind(models.TextChoices):
        # The stored value 'budget' stays for saved drafts; only the label changed.
        BUDGET = 'budget', _('Salary calculation')
        YIELD = 'yield', _('Yield simulation')
        CASH_FLOW = 'cash_flow', _('Cash flow plan')
        SHEET = 'sheet', _('Sheet')

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='scenario_drafts')
    name = models.CharField(max_length=120)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    payload = models.JSONField(default=dict)
    schema_version = models.PositiveSmallIntegerField(default=1)
    revision = models.PositiveIntegerField(default=1)
    base_month = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-pk']

    def __str__(self):
        return self.name


class CashCapture(models.Model):
    """Short-lived evidence of the removed cash workspace; never a ledger record.

    Nothing writes this table since package 4.5: Next months captures again
    on each request, in memory (decision D4-08). The table and old rows
    stay. Saved plans keep their own copy of the snapshot, so pruning old
    captures never changes a saved draft.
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
