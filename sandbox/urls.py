# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Old Simulations routes: each name gives a 302 to its Plan route, with the query (decision D4-13).

The calculators and saved scenarios moved to the Plan area in package 4.3b;
package 4.5 removed the old pages. The route names stay, so old links and
bookmarks still open the new pages.
"""
from django.urls import path
from sandbox import views

app_name = 'sandbox'
urlpatterns = [
    path('', views.index, name='index'),
    path('simulation/', views.simulation, name='simulation'),
    path('drafts/', views.drafts, name='drafts'),
    path('drafts/compare/', views.compare, name='compare'),
    path('drafts/<int:pk>/', views.draft_detail, name='draft_detail'),
    path('drafts/<int:pk>/duplicate/', views.draft_duplicate, name='draft_duplicate'),
    path('drafts/<int:pk>/delete/', views.draft_delete, name='draft_delete'),
]
