# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from django.apps import AppConfig


class RetiredAssistantConfig(AppConfig):
    """Keep the migration chain that creates and then drops the assistant tables.

    The product assistant is removed. Published releases created these tables,
    so the app label and its migrations stay until no supported upgrade needs them.
    """

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'assistant'
    verbose_name = 'Removed assistant'
