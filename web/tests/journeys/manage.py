"""Run a Django command of the backend as if now were the instant in JOURNEY_NOW.

The clock moves from that instant on, so records keep their order. Everything in
the backend that asks for the time asks ``django.utils.timezone.now``.
"""

import os
import sys
from datetime import datetime

sys.path.insert(0, os.getcwd())
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

from django.core.management import execute_from_command_line  # noqa: E402
from django.utils import timezone  # noqa: E402

real_now = timezone.now
offset = datetime.fromisoformat(os.environ["JOURNEY_NOW"]) - real_now()
timezone.now = lambda: real_now() + offset

execute_from_command_line(sys.argv)
