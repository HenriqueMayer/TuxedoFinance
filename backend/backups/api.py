"""The backups of the installation, for its first user. Restoring is a command."""

import datetime as dt
from typing import Literal

from allauth.account.internal.flows.reauthentication import did_recently_reauthenticate
from django.core.exceptions import ValidationError
from django.http import FileResponse, Http404
from django.utils.translation import gettext as _
from ninja import Router, Schema
from ninja.errors import HttpError

from accounts import events
from accounts.models import SecurityEvent
from backups import services

router = Router()


class BackupOut(Schema):
    name: str
    #: daily: the one of a day. update: made before an update changed the database.
    kind: Literal["daily", "update"]
    at: dt.datetime
    size: int


class BackupsOut(Schema):
    #: Without a code there are no backups: nothing could encrypt them.
    has_code: bool
    #: Newest first.
    files: list[BackupOut]
    #: Why the last one failed. Empty when it worked.
    error: str
    #: The newest one is older than two days.
    late: bool


class CodeOut(Schema):
    code: str


def _only_owner(request):
    if not services.is_owner(request.user):
        raise Http404


@router.get("", response=BackupsOut, summary="Read the backups")
def read_backups(request):
    _only_owner(request)
    return services.state()


@router.post("/code", response=CodeOut, summary="Create the code that opens the backups")
def create_code(request):
    """The answer is the only time that the code is shown. The password comes just before."""
    _only_owner(request)
    if not did_recently_reauthenticate(request):
        raise HttpError(403, _("Type your password again."))
    code = services.new_code()
    events.record(request.user, SecurityEvent.Kind.NEW_BACKUP_CODE, request)
    return {"code": code}


@router.post("/run", response=BackupsOut, summary="Make a backup now")
def run_backup(request):
    _only_owner(request)
    try:
        services.run_backup()
    except services.NoCode:
        raise ValidationError(_("Create the code of the backups first.")) from None
    except Exception:
        services.logger.exception("The backup failed")  # The answer says why.
    return services.state()


@router.get("/files/{name}", summary="Download a backup")
def download_backup(request, name: str):
    _only_owner(request)
    if name not in {row.name for row in services.backups()}:
        raise Http404
    return FileResponse(
        (services.folder() / name).open("rb"),
        as_attachment=True,
        filename=name,
        content_type="application/octet-stream",
    )
