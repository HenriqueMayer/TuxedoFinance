# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from django.apps import AppConfig


class AssistantConfig(AppConfig):
    """The active assistant app (docs/v2/assistant.md).

    The app label stays ``assistant``, so migrations 0001-0006 and the
    historical tables keep their identity. This config has no ``ready`` hook:
    startup must not read the database or the key file, because an installation
    without a key file and without a saved credential is valid.
    """

    default_auto_field = 'django.db.models.BigAutoField'
    name = 'assistant'
    verbose_name = 'Assistant'
