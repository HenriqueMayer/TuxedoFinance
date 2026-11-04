# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from django.apps import AppConfig


class PlanningConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'planning'

    def ready(self):
        # Category.clean calls this check through the categories hook, so
        # categories (layer 2) does not import planning (decision D4-17).
        from categories.hierarchy import register_change_validator
        from planning.services import validate_budget_category_change
        register_change_validator(validate_budget_category_change)
