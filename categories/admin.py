from django.contrib import admin
from core.admin import FinancialInspectionAdmin

from categories.models import Category


@admin.register(Category)
class CategoryAdmin(FinancialInspectionAdmin):
    list_display = ('name', 'parent_category', 'user', 'created_at')
    list_filter = ('user',)
    search_fields = ('name',)
