"""Every record of one user: to take out, and to delete.

The list comes from the models themselves: a model belongs to a user when it
points to the user, or to another record that does. A new model is in both
operations without a change here.
"""

import csv
import io
import json
import zipfile

from django.apps import apps
from django.contrib.auth import SESSION_KEY, get_user_model
from django.contrib.sessions.models import Session
from django.core.serializers.json import DjangoJSONEncoder
from django.db import connection, transaction

#: What a user owns and the export leaves out: secrets, and what the application
#: writes for itself.
NOT_EXPORTED = {
    "account.EmailAddress",
    "account.EmailConfirmation",
    "accounts.SavedAnswer",
    "auth.User_groups",
    "auth.User_user_permissions",
    "connections.BankBill",
    "connections.Connection",
    "connections.LinkedAccount",
    "ledger.LedgerSyncState",
    "mfa.Authenticator",
    "usersessions.UserSession",
}

ABOUT = """Tuxedo Finance: every record of one user.

records.json  The exact values. Each name is a type of record.
csv/          The same records, one file for each type, for a spreadsheet.

A column that ends in _id has the id of a record of another file.
Dates are year-month-day, instants are in UTC, and decimals use a point.
In the csv files a text that starts with = + - or @ has an apostrophe before
it, so that a spreadsheet does not run it as a formula.
"""


def owned_models():
    """Return ``{model: lookup}``, where the lookup leads from a record to its user."""
    user = get_user_model()
    found = {}
    waiting = [
        model
        for model in apps.get_models(include_auto_created=True)
        if model is not user and not model._meta.proxy
    ]
    while True:
        new = {}
        for model in waiting:
            links = [
                field
                for field in model._meta.concrete_fields
                if field.many_to_one or field.one_to_one
            ]
            direct = [field.name for field in links if field.related_model is user]
            through = [
                f"{field.name}__{found[field.related_model]}"
                for field in links
                if field.related_model in found and not field.null
            ]
            if direct or through:
                new[model] = (direct or through)[0]
        if not new:
            return found
        found.update(new)
        waiting = [model for model in waiting if model not in new]


def _rows(model, lookup, user):
    # The user is the same in every row, so the column says nothing.
    names = [
        field.attname
        for field in model._meta.concrete_fields
        if field.related_model is not get_user_model()
    ]
    return names, list(model._base_manager.filter(**{lookup: user}).order_by("pk").values(*names))


def _cell(value):
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, cls=DjangoJSONEncoder)
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def export(user):
    """Return a ZIP file with every record of ``user``, in JSON and in CSV."""
    kinds = {
        "User": (
            ["username", "email", "date_joined"],
            [{"username": user.username, "email": user.email, "date_joined": user.date_joined}],
        )
    }
    with transaction.atomic():  # One moment of the database for every file.
        for model, lookup in owned_models().items():
            if model._meta.label not in NOT_EXPORTED:
                kinds[model.__name__] = _rows(model, lookup, user)
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as file:
        file.writestr("about.txt", ABOUT)
        records = {kind: rows for kind, (_, rows) in kinds.items()}
        file.writestr(
            "records.json",
            json.dumps(records, ensure_ascii=False, indent=1, cls=DjangoJSONEncoder),
        )
        for kind, (names, rows) in kinds.items():
            table = io.StringIO()
            writer = csv.writer(table, lineterminator="\n")
            writer.writerow(names)
            writer.writerows([_cell(row[name]) for name in names] for row in rows)
            # The byte order mark makes spreadsheet programs read the accents.
            file.writestr(f"csv/{kind}.csv", "\ufeff" + table.getvalue())
    return output.getvalue()


def _empty_the_log():
    """The log of the database (WAL) has the pages of before: write them over."""
    with connection.cursor() as cursor:
        cursor.execute("PRAGMA wal_checkpoint(TRUNCATE)")


@transaction.atomic
def delete(user):
    """Delete ``user`` and every record. The backups that exist still have them.

    The rows leave without the signals and the rules of a deletion: those keep
    the rest of the records of the user right, and there is no rest. The
    database checks at the end that nothing points to a row that left.
    """
    # A session names its user only inside its content.
    for session in Session.objects.all():
        if session.get_decoded().get(SESSION_KEY) == str(user.pk):
            session.delete()
    # A record that is found through another one leaves before it.
    for model, lookup in sorted(owned_models().items(), key=lambda item: -item[1].count("__")):
        keys = model._base_manager.filter(**{lookup: user}).values("pk")
        model._base_manager.filter(pk__in=keys)._raw_delete(connection.alias)
    get_user_model()._base_manager.filter(pk=user.pk)._raw_delete(connection.alias)
    transaction.on_commit(_empty_the_log, robust=True)
