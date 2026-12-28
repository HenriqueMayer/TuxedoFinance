from django.db import models


class DailyWork(models.Model):
    """The last run of a work that happens once a day without the owner."""

    BACKUP = "backup"

    name = models.CharField(max_length=30, primary_key=True)
    #: Set while the work runs, so that two processes do not do it together.
    started_at = models.DateTimeField(null=True)
    succeeded_at = models.DateTimeField(null=True)
    failed_at = models.DateTimeField(null=True)
    #: Why the last run failed. Empty after one that worked.
    error = models.CharField(max_length=300, blank=True)
