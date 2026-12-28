"""A bank connection of one user, and which account here each account of the bank is."""

from django.conf import settings
from django.db import models


class Connection(models.Model):
    """The keys of one bank at one service, and how the last reads went."""

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="bank_connections"
    )
    #: The name of the adapter (``connections.adapters``).
    service = models.CharField(max_length=30)
    #: The name of the bank.
    name = models.CharField(max_length=100)
    #: Each value encrypted by ``config.secret_box``, by the name of its field.
    secrets = models.JSONField(default=dict)
    consent_until = models.DateField(null=True)
    #: The last read that brought everything. A failed, empty or partial one does not move it.
    good_at = models.DateTimeField(null=True)
    tried_at = models.DateTimeField(null=True)
    #: Set while a read runs, so that two processes do not read together.
    started_at = models.DateTimeField(null=True)
    #: Why the last read was not good: a code of ``connections.adapters``.
    problem = models.CharField(max_length=20, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name", "pk"]

    def context(self, field):
        """Say what a secret is, so that it does not open in another place."""
        return f"connection:{self.user_id}:{self.pk}:{field}"


class LinkedAccount(models.Model):
    """One account or card of the bank. Without an account or a card here, it is not read."""

    connection = models.ForeignKey(Connection, on_delete=models.CASCADE, related_name="accounts")
    external_id = models.CharField(max_length=200)
    name = models.CharField(max_length=100)
    kind = models.CharField(max_length=10, choices=[("ACCOUNT", "Account"), ("CARD", "Card")])
    account = models.OneToOneField(
        "banking.BankAccount", on_delete=models.SET_NULL, null=True, related_name="bank_link"
    )
    card = models.OneToOneField(
        "banking.CreditCard", on_delete=models.SET_NULL, null=True, related_name="bank_link"
    )
    #: Rows before this day are not read.
    since = models.DateField(null=True)
    #: How many rows the last good read had. A bank that then sends none did not work.
    rows = models.PositiveIntegerField(default=0)
    #: Rows that the bank did not post yet: they are counted and not recorded.
    pending = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["kind", "name", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["connection", "external_id"], name="connections_unique_account"
            ),
            models.CheckConstraint(
                condition=models.Q(account=None) | models.Q(card=None),
                name="connections_one_target",
            ),
        ]


class BankBill(models.Model):
    """The total that the bank asks for a closed bill. It is compared, and never recorded."""

    linked = models.ForeignKey(LinkedAccount, on_delete=models.CASCADE, related_name="bills")
    #: The month of the invoice here that this bill is.
    reference_month = models.DateField()
    due_date = models.DateField()
    amount = models.DecimalField(max_digits=16, decimal_places=2)

    class Meta:
        ordering = ["reference_month"]
        constraints = [
            models.UniqueConstraint(
                fields=["linked", "reference_month"], name="connections_unique_bill"
            )
        ]
