# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
from django.urls import path
from planning import views

app_name = 'planning'
urlpatterns = [
    # This month, Edit plan and attention (package 4.3a).
    path('', views.this_month, name='index'),
    path('edit/', views.edit_plan, name='edit'),
    path('limits/update/', views.limit_update, name='limit_update'),
    path('attention/settings/', views.attention_settings, name='attention_settings'),
    path('attention/review/', views.attention_review, name='attention_review'),
    # Goals.
    path('goals/', views.goals, name='goals'),
    path('goals/create/', views.goal_form, name='goal_create'),
    path('goals/<int:pk>/', views.goal_detail, name='goal_detail'),
    path('goals/<int:pk>/edit/', views.goal_form, name='goal_update'),
    path('goals/<int:pk>/archive/', views.goal_archive, name='goal_archive'),
    path('goals/<int:pk>/reserve-now/', views.goal_reserve_now, name='goal_reserve_now'),
    path('goals/<int:goal_pk>/reserve/', views.allocation_form, name='allocation_create'),
    path('goals/<int:goal_pk>/reserves/<int:pk>/edit/', views.allocation_form, name='allocation_update'),
    path('reserves/<int:pk>/delete/', views.allocation_delete, name='allocation_delete'),
    # Old route names: 302 to the new routes with the query (decision D4-13).
    path('budgets/', views.legacy('planning:index'), name='budgets'),
    path('budgets/create/', views.legacy('planning:edit'), name='budget_create'),
    path('budgets/<int:pk>/edit/', views.legacy('planning:edit'), name='budget_update'),
    path('budgets/<int:pk>/delete/', views.legacy('planning:edit'), name='budget_delete'),
    path('budgets/copy/', views.legacy('planning:edit'), name='budget_copy'),
    path('cash/<int:pk>/', views.legacy('planning:scenario_detail', keep_pk=True), name='cash_draft'),
    path('tools/', views.legacy('planning:sheet'), name='tools'),
    path('signals/', views.legacy('planning:index'), name='signals'),
    path('signals/settings/', views.legacy('planning:attention_settings'), name='signals_settings'),
    path('signals/review/', views.legacy('planning:index'), name='signal_decision'),
]

# Next months, scenarios and calculators (package 4.3b).
from planning.urls_months import months_patterns  # noqa: E402

urlpatterns += months_patterns
