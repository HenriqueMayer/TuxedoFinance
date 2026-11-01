# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from django.apps import AppConfig


class RetiredAssistantConfig(AppConfig):
    """Keep historical table identity and user-deletion relations only."""

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'assistant'
    verbose_name = 'Retired assistant data'
