from django.contrib import admin
from core.admin import FinancialInspectionAdmin
from django.db import transaction

from banking.models import (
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


@admin.register(Bank)
class BankAdmin(FinancialInspectionAdmin):
    list_display = ('name', 'user', 'updated_at')
    search_fields = ('name', 'user__username')


@admin.register(BankAccount)
class BankAccountAdmin(FinancialInspectionAdmin):
    list_display = ('name', 'bank', 'currency', 'user')
    list_filter = ('currency',)


@admin.register(BankMovement)
class BankMovementAdmin(FinancialInspectionAdmin):
    list_display = ('effective_date', 'account', 'direction', 'kind', 'amount', 'user')
    list_filter = ('direction', 'kind', 'effective_date')


@admin.register(CardInvoice)
class CardInvoiceAdmin(FinancialInspectionAdmin):
    list_display = ('card', 'reference_month', 'due_date', 'amount', 'status')
    list_filter = ('status',)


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
