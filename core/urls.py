"""
URL configuration for core project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.0/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('', include('pages.urls')),
    path('accounts/', include('accounts.urls')),
    path('i18n/', include('django.conf.urls.i18n')),
    path('dashboard/', include('dashboard.urls')),
    path('analytics/', include('dashboard.analytics_urls')),
    path('transactions/', include('transactions.urls')),
    path('categories/', include('categories.urls')),
    path('banking/', include('banking.urls')),
    path('investments/', include('investments.urls')),
    path('sandbox/', include('sandbox.urls')),
    path('planning/', include('planning.urls')),
    path('imports/', include('ingestion.urls')),
]

# The installation gate removes the assistant routes and its entry points for
# all users (docs/v2/assistant.md, assumption A19). Without this include,
# reverse('assistant:...') raises NoReverseMatch, so no template can link the
# page and no view of the app can be reached.
if settings.ASSISTANT_ENABLED:
    urlpatterns.append(path('assistant/', include('assistant.urls')))
