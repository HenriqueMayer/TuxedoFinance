from django.core.exceptions import ValidationError
from django.urls import path, register_converter

from core.dates import parse_month
# The review list lives in Transactions, and its code in planning (decision D4-14).
from planning import review_views
from transactions.views import (
    category_split,
    TransactionCreateView,
    TransactionDeleteView,
    TransactionDuplicateView,
    TransactionExportView,
    TransactionListView,
    TransactionRowEditView,
    TransactionUpdateView,
    QuickTransactionView,
    transaction_effect,
)
from transactions.views import commitments


class MonthConverter:
    """A ``YYYY-MM`` path segment as the first day of the month (``core.dates.parse_month``)."""

    regex = r'[0-9]{4}-[0-9]{2}'

    def to_python(self, value):
        try:
            return parse_month(value)
        except ValidationError:
            # A ValueError makes the URL resolver try the next pattern, and then answer 404.
            raise ValueError(value) from None

    def to_url(self, value):
        return value if isinstance(value, str) else value.strftime('%Y-%m')


register_converter(MonthConverter, 'month')

app_name = 'transactions'

urlpatterns = [
    path('quick/', QuickTransactionView.as_view(), name='quick_create'),
    path('<int:pk>/row/', TransactionRowEditView.as_view(), name='row_edit'),
    path('', TransactionListView.as_view(), name='list'),
    path('export/', TransactionExportView.as_view(), name='export'),
    path('review/', review_views.review, name='review'),
    path('review/decision/', review_views.review_decision, name='review_decision'),
    path('review/settings/', review_views.review_settings, name='review_settings'),
    path('create/', TransactionCreateView.as_view(), name='create'),
    path('<int:pk>/edit/', TransactionUpdateView.as_view(), name='update'),
    path('<int:pk>/duplicate/', TransactionDuplicateView.as_view(), name='duplicate'),
    path('<int:pk>/effect/', transaction_effect, name='effect'),
    path('<int:pk>/split/', category_split, name='split'),
    path('<int:pk>/delete/', TransactionDeleteView.as_view(), name='delete'),
    # Recurring commitments (R4): the monthly schedule of one fixed source.
    path('<int:pk>/schedule/', commitments.schedule_page, name='schedule'),
    path('<int:pk>/schedule/amount/', commitments.schedule_amount, name='schedule_amount'),
    path('<int:pk>/schedule/amount/<month:month>/remove/', commitments.schedule_amount_remove,
         name='schedule_amount_remove'),
    path('<int:pk>/schedule/<month:month>/skip/', commitments.occurrence_skip, name='occurrence_skip'),
    path('<int:pk>/schedule/<month:month>/adjust/', commitments.occurrence_adjust, name='occurrence_adjust'),
    path('<int:pk>/schedule/<month:month>/confirm/', commitments.occurrence_confirm, name='occurrence_confirm'),
    path('<int:pk>/schedule/<month:month>/restore/', commitments.occurrence_restore, name='occurrence_restore'),
]
