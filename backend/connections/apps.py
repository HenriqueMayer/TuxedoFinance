from django.apps import AppConfig
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class ConnectionsConfig(AppConfig):
    name = "connections"

    def ready(self):
        from connections.adapters import KNOWN

        unknown = sorted(set(settings.BANK_SERVICES) - set(KNOWN))
        if unknown:
            raise ImproperlyConfigured(
                f"TUXEDO_BANK_SERVICES names an unknown service: {', '.join(unknown)}."
            )
