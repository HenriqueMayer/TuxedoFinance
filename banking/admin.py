from collections import defaultdict

from django.contrib import admin
from django.contrib.admin.views.main import ChangeList
from django.utils.translation import gettext_lazy as _
from core.admin import FinancialInspectionAdmin
from django.db import transaction

from banking.models import (
    BalanceCheckpoint,
    Bank,
    BankAccount,
    BankMovement,
    BankTransfer,
    CardInvoice,
    CardInvoiceCredit,
    CreditCard,
    DebitCard,
    ExchangeRate,
    LoyaltyEntry,
    LoyaltyProgram,
    RewardRedemption,
)
from banking.settlements import attach_invoice_states


@admin.register(Bank)
class BankAdmin(FinancialInspectionAdmin):
    list_display = ('name', 'user', 'updated_at')
    search_fields = ('name', 'user__username')


@admin.register(BankAccount)
class BankAccountAdmin(FinancialInspectionAdmin):
    list_display = ('name', 'bank', 'currency', 'user')
    list_filter = ('currency',)


@admin.register(BalanceCheckpoint)
class BalanceCheckpointAdmin(FinancialInspectionAdmin):
    list_display = ('date', 'account', 'statement_balance', 'adjustment', 'user')
    list_select_related = ('account__bank',)


@admin.register(BankMovement)
class BankMovementAdmin(FinancialInspectionAdmin):
    list_display = ('effective_date', 'account', 'direction', 'kind', 'amount', 'user')
    list_filter = ('direction', 'kind', 'effective_date')


class CardInvoiceChangeList(ChangeList):
    def get_results(self, request):
        super().get_results(request)
        # Calculate the state of the shown page for each owner at once.
        # Iterating the page keeps its rows, so the template shows them.
        owners = defaultdict(list)
        for invoice in self.result_list:
            owners[invoice.user_id].append(invoice)
        for invoices in owners.values():
            attach_invoice_states(invoices)


@admin.register(CardInvoice)
class CardInvoiceAdmin(FinancialInspectionAdmin):
    # The stored status and paid_at columns are a cache of the last
    # synchronization. The pages show the status as of today, without a
    # filter on the column.
    list_display = ('card', 'reference_month', 'due_date', 'amount', 'current_status_label')
    list_select_related = ('card',)
    exclude = ('status', 'paid_at')
    readonly_fields = ('current_status_label',)

    def get_changelist(self, request, **kwargs):
        return CardInvoiceChangeList

    @admin.display(description=_('Status'))
    def current_status_label(self, invoice):
        return invoice.status_label


@admin.register(CardInvoiceCredit)
class CardInvoiceCreditAdmin(admin.ModelAdmin):
    list_display = ('title', 'date', 'reference_month', 'card', 'amount', 'user')
    list_filter = ('reference_month',)
    readonly_fields = ('idempotency_key',)

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + (('user',) if obj else ())

    def save_model(self, request, obj, form, change):
        from banking.credits import save_invoice_credit

        save_invoice_credit(obj, user=obj.user)

    def delete_model(self, request, obj):
        from banking.credits import delete_invoice_credit

        delete_invoice_credit(obj, user=obj.user)

    def delete_queryset(self, request, queryset):
        from banking.credits import delete_invoice_credit

        with transaction.atomic():
            for credit in queryset.select_for_update():
                delete_invoice_credit(credit, user=credit.user)


@admin.register(LoyaltyEntry)
class LoyaltyEntryAdmin(FinancialInspectionAdmin):
    list_display = ('date', 'program', 'direction', 'kind', 'amount', 'user')
    list_filter = ('direction', 'kind')


admin.site.register(DebitCard, FinancialInspectionAdmin)
admin.site.register(CreditCard, FinancialInspectionAdmin)
admin.site.register(BankTransfer, FinancialInspectionAdmin)
admin.site.register(LoyaltyProgram, FinancialInspectionAdmin)
admin.site.register(RewardRedemption, FinancialInspectionAdmin)
admin.site.register(ExchangeRate, FinancialInspectionAdmin)
