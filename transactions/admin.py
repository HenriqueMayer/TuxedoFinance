from django.contrib import admin
from core.admin import FinancialInspectionAdmin
from django.utils.translation import gettext_lazy as _

from transactions.models import OccurrenceOverride, ScheduleAmount, Transaction


@admin.register(Transaction)
class TransactionAdmin(FinancialInspectionAdmin):
    list_display = (
        'title',
        'transaction_type',
        'amount',
        'date',
        'is_fixed',
        'fixed_until',
        'installments',
        'category',
        'payment_channel',
        'payment_label',
        'user',
    )
    list_filter = (
        'user',
        'transaction_type',
        'is_fixed',
        'installments',
        'category',
        'payment_channel',
        'requires_confirmation',
    )
    search_fields = (
        'title', 'notes', 'bank_account__name', 'debit_card__name',
        'credit_card__name',
    )
    date_hierarchy = 'date'

    def has_change_permission(self, request, obj=None):
        return not (obj and obj.reward_redemption_id) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return not (obj and obj.reward_redemption_id) and super().has_delete_permission(request, obj)

    @admin.display(description=_('Payment label'))
    def payment_label(self, transaction):
        return transaction.payment_label


@admin.register(ScheduleAmount)
class ScheduleAmountAdmin(FinancialInspectionAdmin):
    list_display = ('transaction', 'effective_month', 'amount', 'user')
    list_filter = ('user',)
    search_fields = ('transaction__title',)


@admin.register(OccurrenceOverride)
class OccurrenceOverrideAdmin(FinancialInspectionAdmin):
    list_display = ('transaction', 'month', 'status', 'amount', 'date', 'user')
    list_filter = ('user', 'status')
    search_fields = ('transaction__title',)
