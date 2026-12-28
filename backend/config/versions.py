"""The version of a record: a change of an old copy is refused, not written over a newer one.

The version is calculated from the values that the form of the record shows,
so nothing is stored and a save without a change keeps it. The client sends
the version that its form opened with in ``If-Match``.
"""

import hashlib
import json

from django.db import models

DATES = ("created_at", "updated_at")


class OldVersion(Exception):
    """The record changed after the version that the request names."""


def _text(field, value):
    # An unsaved Decimal("5") and the stored Decimal("5.00") are one value.
    if value is not None and isinstance(field, models.DecimalField):
        return f"{value:.{field.decimal_places}f}"
    return value


def version_of(record, fields=None):
    """Return the version of a model instance (its ``fields``, or every column) or of plain data."""
    if isinstance(record, models.Model):
        record = {
            field.attname: _text(field, getattr(record, field.attname))
            for field in record._meta.concrete_fields
            if (field.name in fields if fields else field.name not in DATES)
        }
    text = json.dumps(record, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def check_version(request, version):
    """Raise ``OldVersion`` when the request names another version than ``version``."""
    wanted = request.headers.get("If-Match")
    if wanted and wanted != version:
        raise OldVersion
