from django.urls import path

from transactions.views import (
    category_split,
    TransactionCreateView,
    TransactionDeleteView,
    TransactionDuplicateView,
    TransactionExportView,
    TransactionListView,
    TransactionUpdateView,
    transaction_effect,
)

app_name = 'transactions'

urlpatterns = [
    path('', TransactionListView.as_view(), name='list'),
    path('export/', TransactionExportView.as_view(), name='export'),
    path('create/', TransactionCreateView.as_view(), name='create'),
    path('<int:pk>/edit/', TransactionUpdateView.as_view(), name='update'),
    path('<int:pk>/duplicate/', TransactionDuplicateView.as_view(), name='duplicate'),
    path('<int:pk>/effect/', transaction_effect, name='effect'),
    path('<int:pk>/split/', category_split, name='split'),
    path('<int:pk>/delete/', TransactionDeleteView.as_view(), name='delete'),
]
