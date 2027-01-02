"""Local statement evidence and explicitly reviewed accounting decisions."""

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _


class ImportBatch(models.Model):
    class Status(models.TextChoices):
        STAGED = "STAGED", _("Choose columns")
        READY = "READY", _("Review entries")
        CONFIRMED = "CONFIRMED", _("Confirmed")
        UNDONE = "UNDONE", _("Undone")

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    #: A statement is of one account or of one credit card.
    account = models.ForeignKey(
        "banking.BankAccount", on_delete=models.PROTECT, null=True, blank=True
    )
    card = models.ForeignKey("banking.CreditCard", on_delete=models.PROTECT, null=True, blank=True)
    file_name = models.CharField(max_length=255)
    file_hash = models.CharField(max_length=64)
    #: BANK: the rows came from a connection (``ledger.bank_rows``), not from a file.
    file_format = models.CharField(
        max_length=4, choices=[("CSV", "CSV"), ("OFX", "OFX"), ("BANK", "Bank service")]
    )
    encoding = models.CharField(max_length=20, default="utf-8-sig")
    #: The text of a CSV file, to read its columns again. It leaves with the confirmation.
    raw_text = models.TextField(blank=True)
    headers = models.JSONField(default=list)
    mapping = models.JSONField(default=dict)
    closing_balance = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    closing_date = models.DateField(null=True, blank=True)
    reconciliation_at_confirmation = models.JSONField(default=dict)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STAGED)
    #: The reviews that were confirmed together have the same one, and are undone together.
    approval = models.UUIDField(null=True, blank=True, db_index=True)
    confirmed_at = models.DateTimeField(null=True, blank=True)
    #: The financial date of the confirmation: a later row was still in the future.
    confirmed_on = models.DateField(null=True, blank=True)
    undone_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at", "-pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["user", "account", "file_hash"],
                condition=~models.Q(status="UNDONE"),
                name="ledger_statement_unique_active_file",
            ),
            models.UniqueConstraint(
                fields=["user", "card", "file_hash"],
                condition=~models.Q(status="UNDONE"),
                name="ledger_statement_unique_active_card_file",
            ),
            models.CheckConstraint(
                condition=models.Q(account__isnull=False, card__isnull=True)
                | models.Q(account__isnull=True, card__isnull=False),
                name="ledger_statement_one_source",
            ),
        ]

    @property
    def source(self):
        """Return the filter of the account or of the card of this statement."""
        if self.card_id is not None:
            return {"card_id": self.card_id}
        return {"account_id": self.account_id}

    @property
    def cash_account(self):
        """Return the account, or the account that pays the card."""
        return self.account if self.card_id is None else self.card.account

    @property
    def source_name(self):
        return f"{self.cash_account.bank.name} · {(self.card or self.account).name}"


class ImportedRow(models.Model):
    class Action(models.TextChoices):
        SKIP = "SKIP", _("Skip")
        CREATE = "CREATE", _("Create income or expense")
        PLAN = "PLAN", _("Create purchase in installments")
        JOIN = "JOIN", _("Another installment of a row of this statement")
        EXPECTED = "EXPECTED", _("Take the place of an expected month")
        MATCH = "MATCH", _("Match an existing record")
        PAY_INVOICE = "PAY_INVOICE", _("Confirm invoice payment")
        TRANSFER = "TRANSFER", _("Transfer between my accounts")

    class Suggestion(models.TextChoices):
        # The client writes the texts: these names are not shown.
        OWNER = "OWNER", "Last choice of the owner"
        BANK = "BANK", "Bank"
        RULE = "RULE", "Word of the description"

    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="rows")
    number = models.PositiveSmallIntegerField()
    date = models.DateField()
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    description = models.CharField(max_length=1000)
    external_id = models.CharField(max_length=255, blank=True)
    #: What the bank says now, when it changed the amount after the review.
    bank_amount = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    #: "3 of 10", for a row of a card that says it.
    installment = models.PositiveSmallIntegerField(null=True, blank=True)
    installments = models.PositiveSmallIntegerField(null=True, blank=True)
    #: The statement month of a row of a card.
    bill_month = models.DateField(null=True, blank=True)
    #: What the bank says that the row is: a key of ``ledger.category_keys``.
    bank_category = models.CharField(max_length=30, blank=True)
    action = models.CharField(max_length=11, choices=Action.choices, blank=True)
    #: Where the category came from. Empty when the owner chose it.
    suggested_by = models.CharField(max_length=5, choices=Suggestion.choices, blank=True)
    category = models.ForeignKey(
        "ledger.Category", on_delete=models.SET_NULL, null=True, blank=True
    )
    #: The key of a category that the owner does not have. The approval creates it. The
    #: row still has no action, so its review alone cannot be confirmed.
    new_category = models.CharField(max_length=30, blank=True)
    #: The owner marked the row as seen. It changes no record.
    checked = models.BooleanField(default=False)
    #: The owner said that the row is not the proposed transfer or payment.
    refused = models.BooleanField(default=False)
    matched_movement = models.ForeignKey(
        "banking.BankMovement",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_matches",
    )
    #: The purchase that a row of a card is, or the repeating entry that expected the row.
    matched_transaction = models.ForeignKey(
        "ledger.Transaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_matches",
    )
    #: The month of ``matched_transaction``: of an installment or of a repeating entry.
    matched_month = models.DateField(null=True, blank=True)
    #: For JOIN: the row of this statement that creates the purchase.
    joined_row = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True)
    invoice = models.ForeignKey(
        "banking.CardInvoice", on_delete=models.SET_NULL, null=True, blank=True
    )
    counterparty_account = models.ForeignKey(
        "banking.BankAccount", on_delete=models.SET_NULL, null=True, blank=True
    )
    created_transaction = models.ForeignKey(
        "ledger.Transaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_provenance",
    )
    created_payment = models.ForeignKey(
        "banking.InvoicePayment",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_provenance",
    )
    created_transfer = models.ForeignKey(
        "banking.BankTransfer",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="statement_provenance",
    )
    created_snapshot = models.JSONField(default=dict)

    class Meta:
        ordering = ["number", "pk"]
        constraints = [
            models.UniqueConstraint(
                fields=["batch", "number"], name="ledger_statement_unique_row_number"
            )
        ]


class ExternalStatementIdentity(models.Model):
    """The bank identifier of a reviewed row, also of a skipped one, so it does not come back.

    An identifier belongs to one account or card. Rows without an identifier
    are compared by their content, and only as a suggestion.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    account = models.ForeignKey(
        "banking.BankAccount", on_delete=models.PROTECT, null=True, blank=True
    )
    card = models.ForeignKey("banking.CreditCard", on_delete=models.PROTECT, null=True, blank=True)
    external_id = models.CharField(max_length=255)
    row = models.OneToOneField(ImportedRow, on_delete=models.CASCADE, related_name="identity")

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["user", "account", "external_id"],
                name="ledger_statement_unique_bank_identifier",
            ),
            models.UniqueConstraint(
                fields=["user", "card", "external_id"],
                name="ledger_statement_unique_card_identifier",
            ),
            models.CheckConstraint(
                condition=models.Q(account__isnull=False, card__isnull=True)
                | models.Q(account__isnull=True, card__isnull=False),
                name="ledger_statement_identifier_one_source",
            ),
        ]
