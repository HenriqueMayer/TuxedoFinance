"""Create the accounts and cards that the connected banks need here.

``preview`` says what the banks know and records nothing. ``create`` records
what the owner checked, and links each one. The balance of the first day is a
proposal: the balance of the bank today, without the rows that came since.
"""

import logging
from collections import Counter

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from banking.models import BankAccount
from banking.services import open_account, open_card
from config import clock, secret_box
from config.limits import record_number
from config.ownership import owned_choice
from connections import adapters, services
from connections.adapters import BankError
from connections.models import Connection, LinkedAccount

logger = logging.getLogger(__name__)


def _check_day(since):
    if since > clock.today():
        raise ValidationError({"since": _("Choose today or a day before.")})


def _safely(action):
    """Return ``(result, problem)``. A failure of the service is a code, as in a read."""
    try:
        return action(), ""
    except BankError as error:
        return None, error.code
    except secret_box.SecretLost:
        return None, adapters.KEY_LOST
    except Exception as error:
        logger.error("The setup of a bank failed: %s", type(error).__name__)
        return None, adapters.STRANGE


def preview(user, since):
    """Return a proposal for each account of a bank that is nothing here yet."""
    _check_day(since)
    items = []
    for connection in Connection.objects.filter(user=user).prefetch_related("accounts"):
        links = list(connection.accounts.all())
        if all(linked.account_id or linked.card_id for linked in links):
            continue

        def ask(connection=connection):
            bank = services.open_connection(connection)
            return bank, {item.id: item for item in bank.accounts()}

        found, problem = _safely(ask)
        bank, known = found or (None, {})
        for linked in links:
            if not (linked.account_id or linked.card_id):
                remote = known.get(linked.external_id)
                items.append(
                    _proposal(connection, links, linked)
                    | _said(bank, remote, since, problem or ("" if remote else adapters.PARTIAL))
                )
    return {"since": since, "items": items}


def _proposal(connection, links, linked):
    return {
        "linked_id": linked.pk,
        "kind": linked.kind,
        "bank_name": connection.name,
        "name": linked.name,
        "account": _payer(links) if linked.kind == adapters.CARD else None,
    }


def _payer(links):
    """Return the account of the same bank that pays its card: one here, or one to create."""
    accounts = [item for item in links if item.kind == adapters.ACCOUNT]
    here = next((item for item in accounts if item.account_id), None)
    if here:
        return f"account:{here.account_id}"
    return f"new:{accounts[0].pk}" if accounts else None


def _said(bank, remote, since, problem):
    """Return what the service says of one account. None is what the owner has to type."""
    said = dict.fromkeys(("bank_balance", "opening_balance", "closing_day", "due_day"))
    if not problem and remote.kind == adapters.ACCOUNT:
        said["bank_balance"] = remote.balance
        rows, problem = _safely(lambda: bank.rows(remote, since))
        if rows is not None and remote.balance is not None:
            today = clock.today()
            said["opening_balance"] = remote.balance - sum(
                item.row.amount for item in rows if not item.pending and item.row.date <= today
            )
    elif not problem:
        said["closing_day"] = remote.closing_day
        said["due_day"] = remote.due_day or _usual_due_day(bank, remote)
    return said | {"problem": services.problem_text(problem)}


def _usual_due_day(bank, remote):
    """Return the most common day of the bills: a bank moves one that is not a working day."""
    bills, _problem = _safely(lambda: bank.bills(remote))
    days = Counter(bill.due_date.day for bill in bills or ())
    return days.most_common(1)[0][0] if days else None


@transaction.atomic
def create(user, since, accounts, cards):
    """Create and link every account and card of the request, or none of them."""
    _check_day(since)
    errors, created = {}, {}
    for item in accounts:
        with _errors_of(item, errors):
            linked = _waiting(user, item, adapters.ACCOUNT)
            account = open_account(
                user, item["bank_name"], item["name"], item["opening_balance"], since
            )
            services.link(user, linked, f"account:{account.pk}", since)
            created[f"new:{linked.pk}"] = account
    for item in cards:
        with _errors_of(item, errors):
            linked = _waiting(user, item, adapters.CARD)
            account = created.get(item["account"]) or _existing(user, item["account"])
            card = open_card(user, account, item["name"], item["closing_day"], item["due_day"])
            services.link(user, linked, f"credit:{card.pk}", since)
    if errors:
        raise ValidationError(errors)


class _errors_of:  # noqa: N801
    """Collect the errors of one row under its own name, such as ``12.name``."""

    def __init__(self, item, errors):
        self.row, self.errors = item["linked_id"], errors

    def __enter__(self):
        # A row that fails in the database does not stop the check of the next ones.
        self.point = transaction.atomic()
        self.point.__enter__()

    def __exit__(self, kind, error, trace):
        self.point.__exit__(kind, error, trace)
        if not isinstance(error, ValidationError):
            return False
        for field, messages in error.message_dict.items():
            # The only rule of a whole record is that its name is not repeated.
            name = "name" if field == "__all__" else field
            self.errors.setdefault(f"{self.row}.{name}", []).extend(messages)
        return True


def _waiting(user, item, kind):
    linked = LinkedAccount.objects.filter(
        pk=item["linked_id"], kind=kind, connection__user=user, account=None, card=None
    ).first()
    if linked is None:
        raise ValidationError({"target": _("This account of the bank is already linked.")})
    return linked


def _existing(user, target):
    kind, _separator, number = target.partition(":")
    return owned_choice(
        BankAccount, user, record_number(number) if kind == "account" else None, "account"
    )
