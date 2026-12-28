"""Do the daily work that is due. ``compose.yaml`` runs it in a service of its own."""

import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from backups import services as backups
from connections import services as connections

logger = logging.getLogger(__name__)


def run_all():
    """Do each work, also after one that failed. Return the failures."""
    failures = []
    for work in (backups.run_due, connections.read_due):
        try:
            work()
        except Exception as error:
            failures.append(error)
    return failures


class Command(BaseCommand):
    help = "Do the daily work that is due, once each day."

    def add_arguments(self, parser):
        parser.add_argument(
            "--every", type=int, metavar="SECONDS", help="Do not end: look again after this time."
        )

    def handle(self, *args, every, **options):
        while True:
            failures = run_all()
            if not every:
                if failures:
                    raise failures[0]
                return
            for error in failures:
                # The screen shows the reason, and the next pass tries again.
                logger.error("The daily work failed", exc_info=error)
            close_old_connections()
            time.sleep(every)
