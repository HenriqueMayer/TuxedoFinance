"""Connect a bank, read it, and forget its keys.

The service is called outside a transaction of the database: SQLite has one
writer, and a slow bank would stop every save of the installation. A read
first brings everything and then writes once.
"""

import logging
from dataclasses import replace
from datetime import timedelta

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.utils.translation import gettext as _

from banking.card_calendar import month_due_near
from banking.models import BankAccount, CreditCard
from banking.settlements import confirm_payments_from
from config import clock, secret_box
from config.ownership import owned_choice
from connections import adapters
from connections.adapters import BankError
from connections.models import BankBill, Connection, LinkedAccount
from ledger import bank_rows

logger = logging.getLogger(__name__)

#: A read that did not end after this time was interrupted.
INTERRUPTED = timedelta(minutes=10)
#: The daily read tries a bank that failed again after this time.
TRY_AGAIN = timedelta(hours=3)
MAX_VALUE = 500


def problem_text(code):
    """Say why a read was not good, and what the owner can do."""
    return {
        "": "",
        adapters.WRONG_KEYS: _(
            "The service refused the keys. Remove this connection and add it with new keys."
        ),
        adapters.NOT_FOUND: _("The service does not know this bank. Check its identifier."),
        adapters.ENDED: _(
            "The consent ended, so new rows do not arrive. Renew it at the service or at the bank."
        ),
        adapters.WAITING: _("The bank waits for you: open the service and finish the access."),
        adapters.OLD: _("The service could not read the bank. It tries again by itself."),
        adapters.PARTIAL: _("The bank sent only a part. The rows that arrived are in the review."),
        adapters.EMPTY: _("The bank sent no rows where it had some. Nothing was changed."),
        adapters.BUSY: _("The service asks to wait. Try again in some minutes."),
        adapters.UNREACHABLE: _("The service did not answer. Check the internet and try again."),
        adapters.STRANGE: _(
            "The service answered something that this version does not understand."
        ),
        adapters.KEY_LOST: _(
            "The key that opens the stored values is missing. Remove this connection and add it again."
        ),
        adapters.OFF: _("This installation does not use this service."),
    }[code]


def _log(what, error):
    # Only the type: the text of an error can have a value of the bank.
    logger.error("The %s of a bank failed: %s", what, type(error).__name__)


def _values(connection):
    return {
        field: secret_box.unseal(value, connection.context(field))
        for field, value in connection.secrets.items()
    }


def _open(service_id, values):
    adapter = adapters.load(service_id)
    if adapter is None:
        raise BankError(adapters.OFF)
    return adapter.open_bank(values)


def open_connection(connection):
    """Open the bank of a stored connection, or raise ``BankError`` or ``SecretLost``."""
    return _open(connection.service, _values(connection))


def _typed_values(user, service, values, keys_of):
    """Return the value of each field, with the shared ones of another connection."""
    lent = {}
    if keys_of is not None:
        other = owned_choice(Connection, user, keys_of, "keys_of")
        if other.service != service.id:
            raise ValidationError({"keys_of": _("Choose a connection of the same service.")})
        try:
            lent = _values(other)
        except secret_box.SecretLost:
            raise ValidationError({"keys_of": problem_text(adapters.KEY_LOST)}) from None
    result, errors = {}, {}
    for field in service.fields:
        value = values.get(field.name, "").strip()
        if not value and field.shared:
            value = lent.get(field.name, "")
        if not value:
            errors[field.name] = _("This field is required.")
        elif len(value) > MAX_VALUE:
            errors[field.name] = _("This text is too long.")
        result[field.name] = value
    if errors:
        raise ValidationError(errors)
    return result


def connect(user, service_id, values, keys_of=None):
    """Store a connection whose keys the service accepted. Nothing is read yet."""
    adapter = adapters.load(service_id)
    if adapter is None:
        raise ValidationError({"service": problem_text(adapters.OFF)})
    values = _typed_values(user, adapter.SERVICE, values, keys_of)
    for other in Connection.objects.filter(user=user, service=service_id):
        try:
            if _values(other) == values:
                raise ValidationError(_("This bank is already connected."))
        except secret_box.SecretLost:
            continue
    try:
        bank = adapter.open_bank(values)
        state, accounts = bank.state(), bank.accounts()
    except BankError as error:
        raise ValidationError(problem_text(error.code)) from None
    except Exception as error:
        _log("connection", error)
        raise ValidationError(problem_text(adapters.STRANGE)) from None
    with transaction.atomic():
        connection = Connection.objects.create(
            user=user,
            service=service_id,
            name=state.name[:100],
            consent_until=state.consent_until,
            problem=state.problem,
        )
        connection.secrets = {
            field: secret_box.seal(value, connection.context(field))
            for field, value in values.items()
        }
        connection.save(update_fields=["secrets"])
        _list_accounts(connection, accounts)
    return connection


def _list_accounts(connection, accounts):
    known = set(connection.accounts.values_list("external_id", flat=True))
    LinkedAccount.objects.bulk_create(
        LinkedAccount(
            connection=connection, external_id=item.id, name=item.name[:100], kind=item.kind
        )
        for item in accounts
        if item.id not in known
    )


def link(user, linked, target, since):
    """Say which account or card here ``linked`` is, or that it is not read (``target`` None)."""
    before = {"account_id": linked.account_id, "card_id": linked.card_id}
    linked.account = linked.card = None
    if target is None:
        linked.since = None
    else:
        kind, _separator, number = target.partition(":")
        if (kind, linked.kind) not in (("account", "ACCOUNT"), ("credit", "CARD")):
            raise ValidationError(
                {"target": _("Choose an account for an account, and a card for a card.")}
            )
        if since is None:
            raise ValidationError({"since": _("This field is required.")})
        if since > clock.today():
            raise ValidationError({"since": _("Choose today or a day before.")})
        model, field = (BankAccount, "account") if kind == "account" else (CreditCard, "card")
        record = owned_choice(model, user, int(number) if number.isdigit() else 0, "target")
        if LinkedAccount.objects.filter(**{field: record}).exclude(pk=linked.pk).exists():
            raise ValidationError({"target": _("Another account of a bank is already this one.")})
        setattr(linked, field, record)
        linked.since = since
    # The count belongs to the account and the day of before.
    linked.rows = linked.pending = 0
    with transaction.atomic():
        linked.save()
        after = {"account_id": linked.account_id, "card_id": linked.card_id}
        if before != after:
            linked.bills.all().delete()
            if any(before.values()):
                bank_rows.forget_open(user, **before)
        if linked.card_id:
            opened = linked.card.account.opening_date
            # A payment before the opening balance of the account is already in it.
            confirm_payments_from(linked.card, max(since, opened) if opened else since)


def _bring(connection, links):
    """Call the service. Return ``(state, accounts, {link pk: (rows, bills)}, problem)``."""
    bank = open_connection(connection)
    state, accounts = bank.state(), bank.accounts()
    by_id = {item.id: item for item in accounts}
    problem, brought = state.problem, {}
    for linked in links:
        account = by_id.get(linked.external_id)
        if account is None:
            problem = problem or adapters.PARTIAL
            continue
        try:
            rows = bank.rows(account, linked.since)
        except BankError as error:
            if error.code in (adapters.WRONG_KEYS, adapters.BUSY):
                raise
            problem = problem or adapters.PARTIAL
            continue
        if linked.rows and not rows:
            problem = problem or adapters.EMPTY
            continue
        brought[linked.pk] = rows, _bills(bank, account)
    return state, accounts, brought, problem


def _bills(bank, account):
    """Return the closed bills of a card, or None. The rows are good without them."""
    if account.kind != adapters.CARD:
        return None
    try:
        return bank.bills(account)
    except Exception as error:
        _log("bills", error)
        return None


def _store_bills(linked, bills):
    """Keep the total of each bill. Return ``{bill id: statement month}``."""
    card, months = linked.card, {}
    for bill in sorted(bills or (), key=lambda item: item.due_date):
        months[bill.id] = month_due_near(card.closing_day, card.due_day, bill.due_date)
        # The bank keeps old bills. Before the first day the rows were not read.
        if bill.due_date >= linked.since:
            BankBill.objects.update_or_create(
                linked=linked,
                reference_month=months[bill.id],
                defaults={"due_date": bill.due_date, "amount": bill.amount},
            )
    return months


def read(connection):
    """Read one bank now. Return False when another process is reading it."""
    now = timezone.now()
    row = Connection.objects.filter(pk=connection.pk)
    free = Q(started_at=None) | Q(started_at__lt=now - INTERRUPTED)
    if not row.filter(free).update(started_at=now, tried_at=now):
        return False
    problem = adapters.STRANGE
    try:
        links = list(connection.accounts.exclude(account=None, card=None))
        state, accounts, brought, problem = _bring(connection, links)
        with transaction.atomic():
            # The owner can remove the connection while the bank answers.
            if row.exists():
                _store(connection, links, state, accounts, brought, whole=not problem)
                if not problem:
                    row.update(good_at=timezone.now())
    except BankError as error:
        problem = error.code
    except secret_box.SecretLost:
        problem = adapters.KEY_LOST
    except Exception as error:
        problem = adapters.STRANGE
        _log("read", error)
    finally:
        row.update(started_at=None, problem=problem)
    return True


def _store(connection, links, state, accounts, brought, *, whole):
    connection.name = state.name[:100]
    connection.consent_until = state.consent_until
    connection.save(update_fields=["name", "consent_until"])
    _list_accounts(connection, accounts)
    today = clock.today()
    balances = {item.id: item.balance for item in accounts}
    for linked in links:
        if linked.pk not in brought:
            continue
        # The owner can change the link while the bank answers.
        now = LinkedAccount.objects.filter(
            pk=linked.pk, account=linked.account_id, card=linked.card_id, since=linked.since
        )
        if not now.exists():
            continue
        rows, bills = brought[linked.pk]
        posted = [item.row for item in rows if not item.pending and item.row.date <= today]
        bank_rows.receive(
            connection.user,
            [
                # Two services can give the same identifier.
                replace(item, id=f"{connection.service}:{item.id}")
                for item in posted
                if item.date >= linked.since
            ],
            name=f"{connection.name} · {linked.name}",
            account_id=linked.account_id,
            card_id=linked.card_id,
            balance=balances.get(linked.external_id) if state.read_at else None,
            balance_date=clock.local_date(state.read_at) if state.read_at else None,
            bills=_store_bills(linked, bills) if linked.card_id else None,
            whole=whole,
        )
        bank_rows.pair_transfers(connection.user)
        changes = {"pending": len(rows) - len(posted)}
        if whole:
            changes["rows"] = len(rows)
        now.update(**changes)


def read_due():
    """Read each bank that had no good read today. It can run any number of times."""
    now, today = timezone.now(), clock.today()
    linked = Q(accounts__account__isnull=False) | Q(accounts__card__isnull=False)
    for connection in Connection.objects.filter(
        linked, service__in=settings.BANK_SERVICES
    ).distinct():
        if connection.good_at and clock.local_date(connection.good_at) >= today:
            continue
        if connection.tried_at is None or connection.tried_at < now - TRY_AGAIN:
            read(connection)


def state(user):
    """Return the services of the installation, the connections and the changes of the banks."""
    return {
        "services": adapters.available(),
        "connections": [
            _shown(connection)
            for connection in Connection.objects.filter(user=user).prefetch_related(
                "accounts__account__bank", "accounts__card__account__bank"
            )
        ],
        "changed": [
            {
                "id": row.pk,
                "import_id": row.batch_id,
                "account_name": row.batch.source_name,
                "date": row.date,
                "description": row.description,
                "amount": row.amount,
                "bank_amount": row.bank_amount,
            }
            for row in bank_rows.changed_rows(user)[:50]
        ],
    }


def _shown(connection):
    return {
        "id": connection.pk,
        "service": connection.service,
        "name": connection.name,
        "consent_until": connection.consent_until,
        "good_at": connection.good_at,
        "tried_at": connection.tried_at,
        "problem": problem_text(connection.problem),
        "accounts": [_shown_account(connection, item) for item in connection.accounts.all()],
    }


def _shown_account(connection, linked):
    target, waiting = None, []
    if linked.account_id or linked.card_id:
        target = f"account:{linked.account_id}" if linked.account_id else f"credit:{linked.card_id}"
        waiting = list(
            bank_rows.open_batches(
                connection.user, account_id=linked.account_id, card_id=linked.card_id
            )
        )
    return {
        "id": linked.pk,
        "name": linked.name,
        "kind": linked.kind,
        "target": target,
        "since": linked.since,
        "pending": linked.pending,
        "reviews": [{"id": batch.pk, "rows": batch.rows.count()} for batch in waiting],
    }


def are_used(user):
    return bool(settings.BANK_SERVICES) or Connection.objects.filter(user=user).exists()
