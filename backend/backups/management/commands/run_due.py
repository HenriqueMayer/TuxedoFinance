"""Do the daily work that is due. ``compose.yaml`` runs it in a service of its own."""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from backups import services

logger = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Do the daily work that is due, once each day."

    def add_arguments(self, parser):
        parser.add_argument(
            "--every", type=int, metavar="SECONDS", help="Do not end: look again after this time."
        )

    def handle(self, *args, every, **options):
        while True:
            try:
                services.run_due()
            except Exception:
                if not every:
                    raise
                # The screen shows the reason, and the next pass tries again.
                logger.exception("The daily work failed")
            if not every:
                return
            close_old_connections()
            time.sleep(every)
